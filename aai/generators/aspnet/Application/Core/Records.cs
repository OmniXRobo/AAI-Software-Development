using System.Data.Common;
using System.Text.Json;
using System.Text.RegularExpressions;
using Application.Custom;
using Application.Rules;
using Row = System.Collections.Generic.Dictionary<string, object?>;

namespace Application.Core;

/// <summary>What a person asks for: filter, search text and order.</summary>
public sealed record Ask(List<JsonElement> Filter, string Text, string Sort, string Direction, int Page, int Size, Behind? Behind = null, string Desk = "");

/// <summary>The records behind a report: which report, which of its groups, and the filters above it (a record of another table by its name, and from, to).</summary>
public sealed record Behind(string Report, string? Group, Dictionary<string, JsonElement> Scope);

/// <summary>One choice of a reference field.</summary>
public sealed record Offer(long Id, string Label);

/// <summary>Reads and changes the records of every entity. Every change goes through here: permission, checks, rules, totals and audit in one transaction.</summary>
public sealed partial class Records(Database db, Person person)
{
    private static readonly Dictionary<string, string> Kinds = new()
    {
        ["integer"] = "number", ["decimal"] = "number", ["reference"] = "number", ["text"] = "text", ["boolean"] = "boolean", ["date"] = "date", ["datetime"] = "datetime",
    };

    private static readonly Dictionary<string, string> Said = new()
    {
        ["unknown"] = "This action does not exist.", ["waiting"] = "The record waits for an approval.", ["wrong_state"] = "Not possible in this state.",
        ["not_permitted"] = "Your role does not permit this.", ["same_person"] = "Another person must do this.", ["comment"] = "Write a comment.",
        ["condition"] = "The condition for this step is not met.", ["input"] = "A needed value is missing.", ["nothing_pending"] = "Nothing waits for an approval.",
        ["already"] = "You have already approved.",
    };

    private readonly Access _access = new(db, person);
    private readonly Dictionary<string, Dictionary<long, string>> _titles = [];
    private readonly Dictionary<(string Entity, long Id), string> _parts = [];

    [GeneratedRegex(@"\A-?[0-9]{1,18}\z")]
    private static partial Regex Whole();

    [GeneratedRegex(@"[\x00-\x08\x0b\x0c\x0e-\x1f]")]
    private static partial Regex Control();

    // --- values ------------------------------------------------------------------------------------------------------------
    /// <summary>A value as the application keeps it: decimals as text without rounding, times as 2026-12-24T09:30:00. FormatException when it is not of this type.</summary>
    public static object? Value(Field f, object? v)
    {
        if (v is null or "") return null;
        if (f.Type == "boolean" && v is not string) return Person.Yes(v);
        if (f.Type == "text" && v is JsonElement or System.Collections.IList) throw new FormatException(f.Type);
        if (v is bool) throw new FormatException(f.Type);
        var text = RuleRuntime.Canonical(Kinds[f.Type], f.Type is "text" or "datetime" or "date" ? Convert.ToString(v, System.Globalization.CultureInfo.InvariantCulture) : v);
        return f.Type switch
        {
            "boolean" => text == "true",
            "integer" or "reference" => Whole().IsMatch(text ?? "") ? long.Parse(text!) : throw new FormatException(f.Type),
            _ => text,
        };
    }

    private static object? Given(Field f, JsonElement? v)
    {
        if (f.Type is "integer" or "decimal" or "reference" or "date" or "datetime" && v?.ValueKind is JsonValueKind.True or JsonValueKind.False) throw new FormatException(f.Type);
        return f.Type == "text" && v?.ValueKind is JsonValueKind.True or JsonValueKind.False ? v?.GetRawText() : Value(f, Definition.Plain(v));
    }

    private static string Wrong(Field f, object? v)
    {
        if (v is null) return f.Required ? "required" : "";
        if (f.Values.Count > 0 && !f.Values.Any(x => v.Equals(Value(f, Definition.Plain(x.Value))))) return "not_allowed";
        if (f.Type == "text")
        {
            var length = ((string)v).EnumerateRunes().Count();
            if (Control().IsMatch((string)v)) return "invalid";
            return f.Length > 0 && length > f.Length ? "too_long" : f.Min is { ValueKind: JsonValueKind.Number } least && length < least.GetInt32() ? "too_short" : "";
        }
        if (f.Type == "decimal")
        {
            var parts = ((string)v).TrimStart('-').Split('.');
            if ((parts.Length > 1 && parts[1].Length > f.Scale) || parts[0].TrimStart('0').Length > f.Precision - f.Scale) return "invalid";
        }
        if (f.Type is "integer" or "decimal")
        {
            if (Definition.Plain(f.Min) is string min && Amounts.Compare(v.ToString()!, min) < 0) return "too_small";
            if (Definition.Plain(f.Max) is string max && Amounts.Compare(v.ToString()!, max) > 0) return "too_large";
        }
        return "";
    }

    private static object? Stored(Field f, object? v) => f.Type == "datetime" ? Definition.Stored((string?)v) : f.Type == "decimal" && v is string number ? new Amount(number) : v;

    // --- reading -----------------------------------------------------------------------------------------------------------
    private Sql Visible(string entity, string operation, bool wide = false)
    {
        _access.Require(Definition.Of(entity).Access[operation]);
        return new Sql($" FROM {(wide ? db.ByColumns(entity) : entity)} WHERE ").Add(_access.Limit(entity, operation));
    }

    private Row? Plainly(string entity, long id, bool locking = false) => db.Row($"SELECT * FROM {(locking ? db.Locked(entity) : entity)} WHERE id = ?{(locking ? db.Lock : "")}", id);

    private bool May(string entity, long id, string operation) => db.Count(new Sql($"FROM {entity} WHERE id = ? AND ", id).Add(_access.Limit(entity, operation))) > 0;

    private Row Find(string entity, long id, string operation = "read", bool locking = false)
    {
        var e = Definition.Of(entity);
        if (operation != "read") _access.Require(e.Access[operation]);
        var found = db.Rows(new Sql($"SELECT * FROM {(locking ? db.Locked(entity) : entity)} WHERE id = ? AND ", id).Add(_access.Limit(entity, operation)).Add(locking ? db.Lock : ""));
        if (found.Count > 0) return found[0];
        throw operation != "read" && May(entity, id, "read") ? ApiError.Forbidden("You may see this record but not change it.") : ApiError.NotFound();
    }

    /// <summary>A record that was written must lie inside the data limits of the person who wrote it.</summary>
    private void Inside(string entity, long id)
    {
        if (db.Count(new Sql($"FROM {entity} WHERE id = ?", id).Add(_access.Inside(entity))) == 0) throw new ApiError(403, "outside", "This record is outside the data you may use.");
    }

    private Sql Filter(string entity, List<JsonElement> conditions)
    {
        var e = Definition.Of(entity);
        var all = new Sql("");
        foreach (var c in conditions)
        {
            string Part(string n) => c.ValueKind == JsonValueKind.Object && c.TryGetProperty(n, out var p) && p.ValueKind == JsonValueKind.String ? p.GetString()! : "";
            var (name, op) = (Part("field"), Part("op"));
            var f = e.Fields.GetValueOrDefault(name);
            if ((f is null && !(name == "sys_state" && e.Workflow is not null))
                || op is not ("=" or "!=" or "<" or "<=" or ">" or ">=" or "in" or "is_empty" or "is_not_empty" or "contains"))
            {
                throw new ApiError(400, "filter", "This filter is not known.");
            }
            if (f is not null && !_access.Readable(f)) throw ApiError.Forbidden("You may not see this field.");
            JsonElement? value = c.TryGetProperty("value", out var v) ? v : null;
            if (op == "contains")
            {
                all.Add(" AND ").Add(_access.Contains(name, Definition.Plain(value)?.ToString() ?? ""));
                continue;
            }
            object? One(JsonElement? x) => f is null ? Definition.Plain(x)?.ToString() : Stored(f, Given(f, x));
            try
            {
                var bound = op == "in" ? value?.ValueKind == JsonValueKind.Array ? value.Value.EnumerateArray().Select(x => One(x)).ToList() : [] : op.StartsWith("is_", StringComparison.Ordinal) ? null : One(value);
                all.Add(" AND ").Add(Access.Where(name, op, bound));
            }
            catch (FormatException)
            {
                throw new ApiError(400, "filter", "The value of this filter is not valid.");
            }
        }
        return all;
    }

    private Sql Asked(string entity, Ask ask, bool wide = true)
    {
        var e = Definition.Of(entity);
        var text = ask.Text.Trim();
        // Who types the beginning of a number wants these records. The index of the numbers finds them without reading the table.
        var numbered = new Sql(" AND sys_number LIKE ? ESCAPE '!'", Access.Literally(text.ToUpperInvariant()) + "%");
        var direct = Definition.Of(entity).Number != "" && text.Length >= 5
            && db.Rows(new Sql("SELECT id").Add(Visible(entity, "read")).Add(numbered).Add(" ORDER BY sys_number" + db.Page(1))).Count > 0;
        var q = Visible(entity, "read", wide && !direct).Add(Filter(entity, ask.Filter));
        if (ask.Desk != "")
        {
            var desk = (Definition.All.Desks ?? []).Find(d => d.Key == ask.Desk && d.Entity == entity && person.Has(d.Roles)) ?? throw ApiError.NotFound();
            q.Add(" AND ").Add(_access.Where(entity, desk.Where));
        }
        if (ask.Behind is { } behind)
        {
            var r = Known(behind.Report);
            if (r.Entity != entity) throw ApiError.NotFound();
            q.Add(Counted(r, behind.Scope, out _));
            if (behind.Group is { } group && r.GroupBy != "")
            {
                var f = e.Fields.GetValueOrDefault(r.GroupBy);
                try
                {
                    q.Add(" AND ").Add(group == "" ? new Sql($"{r.GroupBy} IS NULL") : Access.Where(Part(r), "=", r.By is not null || f is null ? group : Stored(f, Value(f, group))));
                }
                catch (FormatException)
                {
                    throw new ApiError(400, "filter", "The value of this filter is not valid.");
                }
            }
        }
        if (text == "") return q;
        if (direct) return q.Add(numbered);
        if (db.Anywhere(entity, "%" + Access.Literally(text.ToLowerInvariant()) + "%") is Sql anywhere)
        {
            q.Add(anywhere);
            // Who may read every text needs no second look. For everyone else the fields decide, so that a hidden text cannot be guessed by a search.
            if (!text.Contains('\u001f') && e.Fields.Values.All(f => f.Type != "text" || _access.Readable(f))) return q;
        }
        q.Add(" AND (1 = 0");
        foreach (var (n, f) in e.Fields) if (f.Type == "text" && _access.Readable(f)) q.Add(" OR ").Add(_access.Contains(n, text));
        if (e.Number != "") q.Add(" OR ").Add(_access.Contains("sys_number", text));
        return q.Add(")");
    }

    private string Order(string entity, Ask ask)
    {
        var e = Definition.Of(entity);
        var sort = ask.Sort == "" ? e.Screen.Sort : ask.Sort;
        var way = (ask.Direction == "" ? e.Screen.Descending : ask.Direction == "desc") ? "DESC" : "ASC";
        if (sort is not ("" or "id" or "sys_state" or "sys_number" or "sys_updated_at") && !(e.Fields.TryGetValue(sort, out var f) && _access.Readable(f)))
        {
            throw new ApiError(400, "sort", "It is not possible to sort by this field.");
        }
        return sort is "" or "id" || (sort == "sys_number" && e.Number == "") ? $" ORDER BY id {way}" : $" ORDER BY {sort} {way}, id {way}";
    }

    public object List(string entity, Ask ask)
    {
        var (page, size) = (Math.Max(1, ask.Page), Math.Clamp(ask.Size, 1, 200));
        var from = Asked(entity, ask);
        var before = (long)(page - 1) * size;
        // First the places in the list, then only the records of this page. The total needs a second look only when there are more pages.
        // Without a question the index of the order gives them at once; with one the whole table counts.
        var plain = ask.Text.Trim() == "" && ask.Filter.Count == 0 && ask.Behind is null && ask.Desk == "";
        var places = new Sql("SELECT id").Add(plain ? Asked(entity, ask, false) : from).Add(Order(entity, ask)).Add(plain ? new Sql(db.Page(size, before)) : db.Part(size, before));
        var found = (plain ? db.Rows(places) : db.Wide(places)).Select(r => r["id"]).ToList();
        var total = found.Count > 0 && found.Count < size ? before + found.Count : found.Count == 0 && page == 1 ? 0 : Convert.ToInt64(db.Wide(new Sql("SELECT count(*) AS n").Add(from))[0]["n"]);
        var rows = found.Count == 0 ? [] : db.Rows(new Sql($"SELECT * FROM {entity} WHERE ").Add(Access.In("id", found)).Add(Order(entity, ask)));
        return new { items = Shown(entity, rows), total, page, size };
    }

    private List<Row> Shown(string entity, List<Row> rows)
    {
        var e = Definition.Of(entity);
        var readable = e.Fields.Where(f => _access.Readable(f.Value)).ToList();
        foreach (var (n, f) in readable) if (f.Type == "reference") Title(f.To, rows.Select(r => r[n]));
        return rows.Select(r =>
        {
            var values = readable.ToDictionary(f => f.Key, f => Value(f.Value, r[f.Key]));
            var item = Head(r);
            item["updated_at"] = Definition.Iso(r["sys_updated_at"]);
            item["updated_by"] = r["sys_updated_by"];
            item["reverses"] = r["sys_reverses"];
            item["values"] = values;
            item["labels"] = readable.Where(f => f.Value.Type == "reference" && values[f.Key] is not null)
                .ToDictionary(f => f.Key, f => (object?)_titles[f.Value.To].GetValueOrDefault((long)values[f.Key]!, ""));
            return item;
        }).ToList();
    }

    private static Row Head(Row r) => new() { ["id"] = r["id"], ["version"] = r["sys_version"], ["number"] = r.GetValueOrDefault("sys_number") ?? "", ["state"] = r["sys_state"] ?? "" };

    /// <summary>The titles of records others refer to. Only the title: a reference that a person may read shows its name.</summary>
    private void Title(string entity, IEnumerable<object?> ids)
    {
        if (!_titles.TryGetValue(entity, out var known)) _titles[entity] = known = [];
        var fresh = ids.Where(i => i is long n && !known.ContainsKey(n)).Distinct().ToList();
        if (fresh.Count == 0) return;
        var rows = db.Rows(new Sql($"SELECT * FROM {entity} WHERE ").Add(Access.In("id", fresh)));
        Parts(entity, rows);
        foreach (var r in rows) known[(long)r["id"]!] = Named(entity, r);
    }

    /// <summary>The names of the records that are part of these titles, such as the stations of a trip.</summary>
    private void Parts(string entity, List<Row> rows)
    {
        var e = Definition.Of(entity);
        foreach (var (n, to) in e.Title.Concat(e.TitleAr ?? []).Distinct().Where(n => e.Fields[n].Type == "reference").Select(n => (n, e.Fields[n].To)))
        {
            var fresh = rows.Select(r => r[n]).Where(i => i is long id && !_parts.ContainsKey((to, id))).Distinct().ToList();
            if (fresh.Count == 0) continue;
            foreach (var r in db.Rows(new Sql($"SELECT * FROM {to} WHERE ").Add(Access.In("id", fresh)))) _parts[(to, (long)r["id"]!)] = Named(to, r, false);
        }
    }

    /// <summary>What people call a record. A reference in the title gives the name of that record, but not again of those behind it.</summary>
    private string Named(string entity, Row r, bool deep = true)
    {
        if (deep) Parts(entity, [r]);
        var e = Definition.Of(entity);
        var names = person.Arabic && e.TitleAr is { } arabic && arabic.Exists(n => r[n] is not null) ? arabic : e.Title; // without an Arabic name the other one
        var parts = names.Where(n => _access.Readable(e.Fields[n]) && (deep || e.Fields[n].Type != "reference"))
            .Select(n => e.Fields[n].Type == "reference" && r[n] is long id ? _parts.GetValueOrDefault((e.Fields[n].To, id)) : e.Fields[n].Type == "datetime" && r[n] is { } moment ? Definition.Clock(moment) : Value(e.Fields[n], r[n])).Prepend(r.GetValueOrDefault("sys_number")).Where(v => v is not null).ToList();
        return parts.Count == 0 ? $"#{r["id"]}" : string.Join(" ", parts);
    }

    public Row Get(string entity, long id)
    {
        var r = Find(entity, id);
        var e = Definition.Of(entity);
        var open = !Locked(entity, r);
        var flow = FlowOf(r);
        var item = Shown(entity, [r])[0];
        bool Can(string op) => open && person.Has(e.Access[op]) && May(entity, id, op) && !ClosedAbove(entity, r, op);
        item["can"] = new { update = Can("update"), delete = Can("delete"), actions = Actions(entity, r), reverse = Reversible(entity, r),
            copy = Definition.Of(entity).Copies is not null && person.Has(Definition.Of(entity).Access["create"]) && r["sys_reverses"] is null };
        item["pending"] = flow?.Pending;
        item["history"] = flow?.History ?? [];
        item["notices"] = flow is not null && e.Workflow!.States[flow.State].Final ? [] : new Bookings(db).Laid(entity, id)
            .Select(x => new { x.Over.Label, x.Over.LabelAr, title = May(x.Table, x.Resource, "read") ? Named(x.Table, Plainly(x.Table, x.Resource)!) : "", from = Definition.Iso(x.From), to = Definition.Iso(x.To) }).ToList<object>();
        return item;
    }

    /// <summary>When a resource, such as a vehicle or a driver, is used between two times, and every reason why it is not available for all of that time.</summary>
    public object Calendar(string entity, long id, string from, string to)
    {
        var r = Find(entity, id);
        if (Definition.Of(entity).Available is null) throw ApiError.NotFound();
        static DateTime? Read(string x) => DateTime.TryParseExact(x, ["yyyy-MM-dd'T'HH:mm", "yyyy-MM-dd'T'HH:mm:ss"], System.Globalization.CultureInfo.InvariantCulture, System.Globalization.DateTimeStyles.None, out var t) ? t : null;
        if (Read(from) is not { } first || Read(to) is not { } last || last <= first || last - first > TimeSpan.FromDays(62)) throw new ApiError(400, "filter", "The value of this filter is not valid.");
        var (start, end) = (first.ToString("yyyy-MM-dd HH:mm:ss", System.Globalization.CultureInfo.InvariantCulture), last.ToString("yyyy-MM-dd HH:mm:ss", System.Globalization.CultureInfo.InvariantCulture));
        var (taken, missing) = Against(entity, r, start, end);
        return new { uses = new Bookings(db).Of(entity, id, start, end, false).Select(Shown).ToList(), taken = taken.Select(Shown).ToList(), missing };
    }

    // Whoever may not see the other record learns only that the time is taken.
    private object Shown((string Entity, long Id, object From, object To) x)
    {
        var (e, seen) = (Definition.Of(x.Entity), May(x.Entity, x.Id, "read"));
        return new { x.Entity, id = seen ? x.Id : (long?)null, title = seen ? Named(x.Entity, Plainly(x.Entity, x.Id)!) : "", e.Label, e.LabelAr, from = Definition.Iso(x.From), to = Definition.Iso(x.To) };
    }

    /// <summary>Everything that speaks against using this record in a time: other uses, and conditions that it does not meet.</summary>
    private (List<(string Entity, long Id, object From, object To)> Taken, List<object> Missing) Against(string entity, Row r, string start, string end)
    {
        var id = (long)r["id"]!;
        var (checks, missing) = (new Checks(db, _access, Name), new List<object>());
        foreach (var fit in Definition.Of(entity).Available ?? [])
        {
            bool Good(string at)
            {
                _access.At = at;
                try
                {
                    return db.Count(new Sql($"FROM {entity} WHERE id = ? AND ", id).Add(_access.Where(entity, fit.Where))) > 0;
                }
                finally
                {
                    _access.At = null;
                }
            }
            if (!Good(start) || !Good(end)) missing.Add(new { message = checks.Said(entity, r, fit.Message), message_ar = checks.Said(entity, r, fit.MessageAr, "", true) });
        }
        return (new Bookings(db).Of(entity, id, start, end, true), missing);
    }

    /// <summary>The record after an own change. Whoever may not see it any more, such as a substitute after the decision, learns only its state.</summary>
    private Row After(string entity, long id, IEnumerable<Reason>? warnings = null)
    {
        Row item;
        if (May(entity, id, "read"))
        {
            item = Get(entity, id);
        }
        else
        {
            item = Head(Plainly(entity, id)!);
            item["hidden"] = true;
        }
        item["warnings"] = (warnings ?? []).ToList();
        return item;
    }

    private static WorkflowRecord? FlowOf(Row r) => r["sys_flow"] is string text ? JsonSerializer.Deserialize<WorkflowRecord>(text, Definition.Json) : null;

    private static bool Locked(string entity, Row r) =>
        r["sys_reverses"] is not null || FlowOf(r)?.Pending is not null || (r["sys_state"] is string s && Definition.Of(entity).LockedStates.Contains(s));

    /// <summary>What this person can do next. A condition is only tested when the action is tried.</summary>
    private List<string> Actions(string entity, Row r)
    {
        var flow = FlowOf(r);
        if (flow is null || r["sys_reverses"] is not null) return [];
        if (flow.Pending is not null)
        {
            if (flow.Pending.By == person.Username) return ["withdraw"];
            var waits = ((string?)r["sys_waiting"] ?? "").Split('|');
            return waits.Contains($"user:{person.Username}") || person.Roles.Any(x => waits.Contains($"role:{x}")) ? ["approve", "reject", "delegate"] : [];
        }
        return Definition.Of(entity).Workflow!.Transitions.Where(t => t.Value.From.Contains(flow.State) && person.Has(t.Value.Roles) && !Definition.Automatic(entity, t.Key)).Where(t => Mine(entity, r, t.Value)).Select(t => t.Key).ToList();
    }

    // --- choices, reports and work -----------------------------------------------------------------------------------------
    /// <summary>The choices of a reference field. Fields it depends on must have a value first; with open they limit the choices only when they have one.</summary>
    public List<Offer> Options(string entity, string field, Dictionary<string, JsonElement> parents, string text, bool open = false, bool all = false)
    {
        var e = Definition.Of(entity);
        if (!e.Fields.TryGetValue(field, out var f) || f.Type != "reference" || !_access.Readable(f)) throw ApiError.NotFound();
        _access.Require([.. e.Access["read"], .. e.Access["create"], .. e.Access["update"]]);
        var to = Definition.Of(f.To);
        var q = new Sql("SELECT *").Add(Visible(f.To, "read"));
        foreach (var (parent, target) in f.FilterBy)
        {
            var id = parents.TryGetValue(parent, out var p) ? Definition.Plain(p)?.ToString() ?? "" : "";
            if (Whole().IsMatch(id)) q.Add($" AND {target} = ?", long.Parse(id));
            else if (!open) return [];
            else if (Under(e, parent, parents) is { } under) q.Add($" AND {target} IN (").Add(under).Add(")");
        }
        string? Typed(string name) => Given(e, parents, name);
        var unsaved = Unsaved(e, parents);
        // A path of a choice starts at a value of the form: trip.category is the category of the trip that is chosen there.
        var form = e.Fields.Keys.ToDictionary(n => n, n => Typed(n) is { } v ? e.Fields[n].Type is "integer" or "reference" ? long.Parse(v) : (object?)v : null);
        // What is not entered yet does not limit the choice: vehicles can be looked at before the times are known. The checks look again when it is saved.
        var conditions = f.Choices.Where(c => c.Path is null || (!open && (c.Path.Contains('.') || !e.Fields.ContainsKey(c.Path))) || form.GetValueOrDefault(c.Path.Split('.')[0]) is not null).ToList();
        if (open) conditions = conditions.Where(c => new[] { c }.Concat(c.All ?? []).All(x => x.Path?.Split('.') is not [var first, var second, ..] || !e.Fields.TryGetValue(first, out var up) || up.Type != "reference" || !unsaved.TryGetValue(up.To, out var above) || above.GetValueOrDefault(second) is not null)).ToList();
        if (!all) q.Add(" AND ").Add(_access.Where(f.To, conditions, path => new Checks(db, _access, Name) { Unsaved = unsaved }.Reach(entity, form, path)));
        if (!all) q.Add(new Bookings(db) { Unsaved = unsaved }.Free(entity, field, Typed, parents.TryGetValue("id", out var self) && self.TryGetInt64(out var id_) ? id_ : null));
        // Each word stands somewhere in what the choice shows: its number, its names, or the names of the records that it names.
        foreach (var word in text.Split(' ', StringSplitOptions.RemoveEmptyEntries).Take(8))
        {
            q.Add(" AND (1 = 0");
            if (to.Number != "") q.Add(" OR ").Add(_access.Contains("sys_number", word));
            foreach (var n in to.Title.Concat(to.TitleAr ?? []).Distinct().Where(n => _access.Readable(to.Fields[n])))
            {
                if (to.Fields[n].Type == "text") q.Add(" OR ").Add(_access.Contains(n, word));
                if (to.Fields[n].Type != "reference") continue;
                var named = Definition.Of(to.Fields[n].To);
                foreach (var name in named.Title.Concat(named.TitleAr ?? []).Distinct().Where(x => named.Fields[x].Type == "text" && _access.Readable(named.Fields[x])))
                {
                    q.Add($" OR {n} IN (SELECT id FROM {to.Fields[n].To} WHERE ").Add(_access.Contains(name, word)).Add(")");
                }
            }
            q.Add(")");
        }
        return db.Rows(q.Add($" ORDER BY {(f.Sort == "" ? to.Title[0] : f.Sort)}{(f.Descending ? " DESC" : "")}, id{db.Page(100)}")).Select(r => new Offer((long)r["id"]!, Named(f.To, r))).ToList();
    }

    /// <summary>A value of a form as it is stored, or null when it is none.</summary>
    private static string? Given(Entity e, Dictionary<string, JsonElement> form, string name)
    {
        try
        {
            if (form.TryGetValue(name, out var whole) && whole.ValueKind == JsonValueKind.Object) return "-1";
            return form.TryGetValue(name, out var v) && e.Fields.TryGetValue(name, out var known) ? Stored(known, Given(known, v))?.ToString() : null;
        }
        catch (FormatException)
        {
            return null;
        }
    }

    /// <summary>A line of a form can name the values of the record above it that is not saved yet, instead of its id.</summary>
    private static Dictionary<string, Row> Unsaved(Entity e, Dictionary<string, JsonElement> form)
    {
        var made = new Dictionary<string, Row>();
        foreach (var (name, v) in form)
        {
            if (v.ValueKind != JsonValueKind.Object || !e.Fields.TryGetValue(name, out var f) || f.Type != "reference") continue;
            var to = Definition.Of(f.To);
            var values = v.EnumerateObject().ToDictionary(x => x.Name, x => x.Value);
            var row = new Row { ["id"] = -1L, ["sys_state"] = null, ["sys_number"] = null };
            foreach (var n in to.Fields.Keys) row[n] = Given(to, values, n) is { } text ? to.Fields[n].Type is "integer" or "reference" ? long.Parse(text, System.Globalization.CultureInfo.InvariantCulture) : to.Fields[n].Type == "boolean" ? text == "True" : text : null;
            made[f.To] = row;
        }
        return made;
    }

    /// <summary>What cannot be chosen now, at most 20, and every reason: for example the vehicles that are in the workshop or on another trip at the time of the form.</summary>
    public List<object> Others(string entity, string field, Dictionary<string, JsonElement> parents, string text)
    {
        var offered = Options(entity, field, parents, text).Select(o => o.Id).ToHashSet();
        var e = Definition.Of(entity);
        var (to, booking) = (e.Fields[field].To, (e.Bookings ?? []).FirstOrDefault(b => b.Resource == field));
        if (booking is null || new Bookings(db) { Unsaved = Unsaved(e, parents) }.Period(entity, booking, n => Given(e, parents, n)) is not var (from, until)) return [];
        var (start, end) = (Definition.Stored(Definition.Iso(from))!, Definition.Stored(Definition.Iso(until))!);
        var own = booking.PeriodOf == "" ? (entity, Id: Given(e, parents, "id") ?? (parents.TryGetValue("id", out var self) ? self.ToString() : "")) : (e.Fields[booking.PeriodOf].To, Id: parents.TryGetValue(booking.PeriodOf, out var up) && up.ValueKind == JsonValueKind.Object && up.TryGetProperty("id", out var known) ? known.ToString() : Given(e, parents, booking.PeriodOf) ?? "");
        var rest = Options(entity, field, parents, text, all: true).Where(o => !offered.Contains(o.Id)).Take(20).ToList();
        if (rest.Count == 0) return [];
        // A condition on the record itself that it does not meet: the vehicle whose status does not allow it to work.
        var unmet = new List<(Condition Of, HashSet<long> Met)>();
        foreach (var c in e.Fields[field].Choices.Where(c => c.Field != "" && c.Path is null && c.Via is null && _access.Readable(Definition.Of(to).Fields[c.Field.Split('.')[0]])))
        {
            var q = new Sql($"SELECT id FROM {to} WHERE id IN ({string.Join(", ", rest.Select(_ => "?"))})", [.. rest.Select(o => (object?)o.Id)]).Add(" AND ").Add(_access.Where(to, [c]));
            unmet.Add((c, db.Rows(q).Select(r => (long)r["id"]!).ToHashSet()));
        }
        return rest.Select(o =>
        {
            var row = Plainly(to, o.Id)!;
            var (taken, missing) = Against(to, row, start, end);
            var state = unmet.Where(u => !u.Met.Contains(o.Id)).Select(u => u.Of.Field.Split('.')[0]).Distinct().Select(n => (Of: Definition.Of(to).Fields[n], Value: row[n])).Select(x => new
            {
                x.Of.Label, x.Of.LabelAr, value = x.Of.Type == "reference" && x.Value is long up && Plainly(x.Of.To, up) is { } named ? Named(x.Of.To, named) : x.Value?.ToString() ?? "",
            }).ToList();
            return (object)new { o.Id, o.Label, taken = taken.Where(x => (x.Entity, x.Id.ToString(System.Globalization.CultureInfo.InvariantCulture)) != own).Select(Shown).ToList(), missing, state };
        }).ToList();
    }

    /// <summary>Whether this person enters this field, or it is worked out.</summary>
    public bool Enters(string entity, string field) => _access.Writable(Definition.Of(entity).Fields[field]);

    /// <summary>The records of a field without a value, when a field above it has one: the areas of the chosen city.</summary>
    private static Sql? Under(Entity e, string field, Dictionary<string, JsonElement> parents)
    {
        var f = e.Fields[field];
        var q = new Sql($"SELECT id FROM {f.To} WHERE 1 = 1");
        var some = false;
        foreach (var (parent, target) in f.FilterBy)
        {
            var id = parents.TryGetValue(parent, out var p) ? Definition.Plain(p)?.ToString() ?? "" : "";
            if (Whole().IsMatch(id)) q.Add($" AND {target} = ?", long.Parse(id));
            else if (Under(e, parent, parents) is { } under) q.Add($" AND {target} IN (").Add(under).Add(")");
            else continue;
            some = true;
        }
        return some ? q : null;
    }

    private static string Amount(object? v)
    {
        var text = v switch
        {
            null => "0",
            double d => decimal.Parse(d.ToString("R", System.Globalization.CultureInfo.InvariantCulture), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture)
                .ToString(System.Globalization.CultureInfo.InvariantCulture),
            _ => Convert.ToString(v, System.Globalization.CultureInfo.InvariantCulture)!,
        };
        return RuleRuntime.Canonical("number", v is double || text.Length > 25 ? Amounts.Rounded(text, 4) : text)!;
    }

    private Report Known(string key)
    {
        var r = Definition.All.Reports.GetValueOrDefault(key) ?? throw ApiError.NotFound();
        _access.Require(r.Roles);
        return r;
    }

    /// <summary>What a report groups by: a field, or the day or month of a time on the clock of the people who use the application.</summary>
    private string Part(Report r) => r.By is null ? r.GroupBy
        : db.Day(r.GroupBy, Definition.Of(r.Entity).Fields[r.GroupBy].Type == "date" ? 0 : Definition.Ahead(), r.By == "month" ? 7 : 10);

    /// <summary>The conditions of a report and the filters above it. <paramref name="left"/>: filters that this report cannot follow, because its records do not know them.</summary>
    private Sql Counted(Report r, Dictionary<string, JsonElement> scope, out List<string> left)
    {
        var e = Definition.Of(r.Entity);
        left = [];
        if (r.Momentary && Definition.Plain(scope.TryGetValue("at", out var asked) ? asked : null)?.ToString() is { Length: > 0 } moment)
        {
            _access.At = Definition.FromClock(moment) ?? throw new ApiError(400, "filter", "The value of this filter is not valid.");
        }
        var all = new Sql(" AND ").Add(_access.Where(r.Entity, r.Where));
        _access.At = null;
        foreach (var (name, v) in scope)
        {
            var value = Definition.Plain(v)?.ToString() ?? "";
            if (value == "") continue;
            if (name == "at")
            {
                if (!r.Momentary) left.Add(name);
                continue;
            }
            if (name is "from" or "to")
            {
                if (r.Period is null && r.Measure is not ("days" or "person_days"))
                {
                    left.Add(name);
                    continue;
                }
                if (!DateOnly.TryParseExact(value, "yyyy-MM-dd", out _)) throw new ApiError(400, "filter", "The value of this filter is not valid.");
                if (r.Period is null) continue;  // the days in each state use them as the first and the last day
                var (above, period) = r.Period.Split('.') is [var up, var under] ? (up, under) : (null, r.Period);  // trip.planned_departure: a time of the record above
                var of = above is null ? e : Definition.Of(e.Fields[above].To);
                var day = $"{db.Dated(period, of.Fields[period].Type == "date" ? 0 : Definition.Ahead(), 10)} {(name == "from" ? ">=" : "<=")} ?";
                all.Add(above is null ? $" AND {day}" : $" AND {above} IN (SELECT id FROM {e.Fields[above].To} WHERE {day})", value);
                continue;
            }
            var (kind, own) = name.Split('.') is [var table, var column] ? (table, column) : (name, "");
            if (Definition.All.ReportFilters?.Contains(name) != true || value.Length > 200 || (own == "" && !Whole().IsMatch(value))) throw new ApiError(400, "filter", "This filter is not known.");
            // Either one record of that table, or all of its records with this text: the trips with a call sign.
            var wanted = own == "" ? null : Having(kind, own, value);
            if (r.Entity == kind)
            {
                all.Add(" AND ").Add(own == "" ? new Sql("id = ?", long.Parse(value)) : wanted!);
                continue;
            }
            Sql At(string place) => own == "" ? new Sql($"{place} = ?", long.Parse(value)) : new Sql($"{place} IN (SELECT id FROM {kind} WHERE ").Add(wanted!).Add(")");
            List<Sql> places = e.Reach?.GetValueOrDefault(kind) is { } ways ? ways.Select(w => Follow(e, w, 0, At)).ToList()
                : e.Limits?.GetValueOrDefault(kind) is { } limits ? limits.Select(p => Access.Up(r.Entity, p, At)).ToList()
                : e.Fields.Where(f => f.Value.To == kind && _access.Readable(f.Value)).Select(f => At(f.Key)).ToList();
            if (places.Count == 0)
            {
                left.Add(name);
                continue;
            }
            all.Add(" AND (1 = 0");
            foreach (var place in places) all.Add(" OR ").Add(place);
            all.Add(")");
        }
        return all;
    }

    /// <summary>A text, a state or a number that the records of a table must have. Of a free text and of the number a part is enough.</summary>
    private Sql Having(string table, string column, string value)
    {
        var e = Definition.Of(table);
        if (!person.Has(e.Access["read"])) throw ApiError.Forbidden();
        if (column == "sys_state") return new Sql("sys_state = ?", value);
        if (column == "sys_number") return _access.Contains(column, value);
        var f = e.Fields[column];
        if (!_access.Readable(f)) throw ApiError.Forbidden();
        return f.Values.Count > 0 ? new Sql($"{column} = ?", value) : _access.Contains(column, value);
    }

    private static Sql Follow(Entity e, List<Way> way, int at, Func<string, Sql> last)
    {
        var step = way[at];
        if (at == way.Count - 1) return last(step.Name);
        return step.Link == "" ? new Sql($"{step.Name} IN (SELECT id FROM {e.Fields[step.Name].To} WHERE ").Add(Follow(Definition.Of(e.Fields[step.Name].To), way, at + 1, last)).Add(")")
            : new Sql($"id IN (SELECT {step.Link} FROM {step.Name} WHERE ").Add(Follow(Definition.Of(step.Name), way, at + 1, last)).Add(")");
    }

    public object Report(string key, Dictionary<string, JsonElement>? scope = null)
    {
        var r = Known(key);
        var e = Definition.Of(r.Entity);
        if (new[] { r.GroupBy, r.Field }.Any(n => n is not ("" or "sys_state") && !_access.Readable(e.Fields[n]))) throw ApiError.Forbidden("You may not see a field of this report.");
        var from = Visible(r.Entity, "read", true).Add(Counted(r, scope ?? [], out var left));
        if (r.Measure == "days") return new { key, left, rows = Days(r, from, scope ?? []) };
        if (r.Measure == "person_days") return new { key, left, year = YearOf(scope ?? []), rows = PeopleDays(r, from, YearOf(scope ?? [])) };
        var what = r.Measure switch { "average" => "avg", "minimum" => "min", "maximum" => "max", var m => m };
        what = (what == "avg" ? db.Average(r.Field) : $"{what}({(r.Field == "" ? "*" : r.Field)})") + " AS amount";
        if (r.GroupBy == "") return new { key, left, rows = new[] { new { group = (object?)null, label = "", value = Amount(db.Wide(new Sql($"SELECT {what}").Add(from))[0]["amount"]) } } };
        var by = r.By is null ? r.GroupBy : db.Dated(r.GroupBy, e.Fields[r.GroupBy].Type == "date" ? 0 : Definition.Ahead(), r.By == "month" ? 7 : 10);
        var rows = db.Wide(new Sql($"SELECT {by} AS part, {what}").Add(from).Add($" GROUP BY {by} ORDER BY {by}{db.Page(500)}"));
        var f = r.By is null ? e.Fields.GetValueOrDefault(r.GroupBy) : null;
        if (r.Every is { } every && f?.Type == "reference" && person.Has(Definition.Of(f.To).Access["read"]))
        {
            // Whoever has nothing to count is listed with 0: drivers without a trip are a result too.
            var there = rows.Select(x => x["part"]).ToHashSet();
            var all = db.Rows(new Sql("SELECT id").Add(Visible(f.To, "read", true)).Add(Counted(new Report("", "", f.To, "", "count", "", every, [], "table", false), scope ?? [], out _)).Add($" ORDER BY id{db.Page(500)}"));
            rows.AddRange(all.Where(x => !there.Contains(x["id"])).Select(x => new Row { ["part"] = x["id"], ["amount"] = 0L }));
        }
        if (f?.Type == "reference") Title(f.To, rows.Select(x => x["part"]));
        return new
        {
            key,
            left,
            rows = rows.Select(x =>
            {
                var part = f is not null ? Value(f, x["part"]) : r.By == "month" && x["part"] is string month ? month[..7] : x["part"];
                return new { group = part, label = part is null ? "" : f?.Type == "reference" ? _titles[f.To].GetValueOrDefault((long)part, "") : part.ToString(), value = Amount(x["amount"]) };
            }).ToList(),
        };
    }

    /// <summary>The year of the last day that was asked for, otherwise this year.</summary>
    private static int YearOf(Dictionary<string, JsonElement> scope) =>
        int.Parse((Definition.Plain(scope.TryGetValue("to", out var v) ? v : null)?.ToString() is { Length: 10 } to ? to : Definition.Today())[..4]);

    /// <summary>The days of the people whose records this person may see. Whoever sees all records also sees the people without one.</summary>
    private List<DayRow> PeopleDays(Report r, Sql from, int year)
    {
        var (e, d) = (Definition.Of(r.Entity), Definition.Of(r.Entity).PersonDays!);
        var records = db.Rows(new Sql("SELECT *").Add(from).Add(DaysOf.Counting(d)).Add($" AND {d.From} <= ? AND {d.To} >= ?", $"{year:0000}-12-31", $"{year:0000}-01-01"));
        var seen = records.Select(x => (long)x["sys_owner"]!).ToHashSet();
        var everybody = e.Access["read"].Any(x => person.Roles.Contains(x) && e.Scopes.GetValueOrDefault(x, "all") == "all" && e.Filters.GetValueOrDefault(x, []).Count == 0);
        var may = e.Access["create"];
        var can = may.Contains("*") || may.Count == 0 ? [] : db.Rows(new Sql("SELECT DISTINCT member FROM sys_user_roles WHERE (valid_until IS NULL OR valid_until > ?) AND ", Definition.Stored(Definition.Now())).Add(Access.In("role", [.. may]))).Select(x => (long)x["member"]!).ToHashSet();
        // On the home page everybody sees the own days, also who may see those of others.
        var people = db.Rows("SELECT id, name, active FROM sys_users ORDER BY name, id").Where(u => r.Dashboard ? (long)u["id"]! == person.Id : (long)u["id"]! is var id && (seen.Contains(id) || (everybody || id == person.Id) && can.Contains(id) && Person.Yes(u["active"])));
        return DaysOf.Table(db, e, d, people, records, year);
    }

    /// <summary>How many days each record was in each state, from the log. A day counts for the state that the record had for most of it. Without dates: this month until today.</summary>
    private List<object> Days(Report r, Sql from, Dictionary<string, JsonElement> scope)
    {
        DateOnly Day(string name, DateOnly other) => DateOnly.TryParseExact(Definition.Plain(scope.TryGetValue(name, out var v) ? v : null)?.ToString(), "yyyy-MM-dd", out var day) ? day : other;
        var today = DateOnly.ParseExact(Definition.Today(), "yyyy-MM-dd");
        var last = Day("to", today) is var to && to > today ? today : to;
        var first = Day("from", new DateOnly(last.Year, last.Month, 1));
        if (last.DayNumber - first.DayNumber > 366) throw new ApiError(400, "filter", "Choose at most one year.");
        var records = db.Rows(new Sql("SELECT *").Add(from).Add($" ORDER BY id{db.Page(500)}"));
        Title(r.Entity, records.Select(x => x["id"]));
        var log = db.Rows(new Sql("SELECT record_id, at, changes FROM sys_audit WHERE entity = ? AND changes LIKE ? AND record_id IN (SELECT id", r.Entity, "%\"sys_state\"%").Add(from).Add(") ORDER BY id")).ToLookup(x => (long)x["record_id"]!);
        var (ahead, now) = (Definition.Ahead(), Definition.Moment(Definition.Now()));
        var rows = new List<object>();
        foreach (var record in records)
        {
            var steps = log[(long)record["id"]!].Select(x => (At: Definition.Moment(x["at"]), State: JsonSerializer.Deserialize<JsonElement>((string)x["changes"]!).GetProperty("sys_state")[1].GetString()))
                .Where(x => x.State is not null).ToList();
            var days = new Dictionary<string, int>();
            for (var day = first; day <= last; day = day.AddDays(1))
            {
                var start = day.ToDateTime(TimeOnly.MinValue).AddMinutes(-ahead);
                var end = start.AddDays(1) < now ? start.AddDays(1) : now;
                var spent = steps.Select((x, i) => (x.State, Time: (i + 1 < steps.Count && steps[i + 1].At < end ? steps[i + 1].At : end) - (x.At > start ? x.At : start))).Where(x => x.Time > TimeSpan.Zero)
                    .GroupBy(x => x.State!).Select(g => (State: g.Key, Time: g.Sum(x => x.Time.Ticks))).ToList();
                if (spent.Count > 0) days[spent.MaxBy(x => x.Time).State] = days.GetValueOrDefault(spent.MaxBy(x => x.Time).State) + 1;
            }
            rows.AddRange(days.OrderByDescending(d => d.Value).Select(d => (object)new { group = record["id"], label = _titles[r.Entity].GetValueOrDefault((long)record["id"]!, ""), state = d.Key, value = d.Value.ToString() }));
        }
        return rows;
    }

    /// <summary>Records that wait for a decision of this person.</summary>
    public List<object> Tasks()
    {
        var tasks = new List<object>();
        foreach (var (name, e) in Definition.All.Entities)
        {
            if (e.Workflow is null) continue;
            foreach (var r in db.Rows(new Sql($"SELECT * FROM {name} WHERE sys_waiting IS NOT NULL AND ").Add(_access.Waiting()).Add(" AND ").Add(_access.Limit(name, "read"))
                         .Add(" ORDER BY id").Add(db.Page(100))))
            {
                var p = FlowOf(r)!.Pending!;
                if (p.By != person.Username) tasks.Add(new { entity = name, id = r["id"], title = Named(name, r), action = p.Action, by = p.By, since = p.At, state = (string?)null });
            }
            foreach (var r in Deciding(name, e))
                tasks.Add(new { entity = name, id = r["id"], title = Named(name, r), action = "", by = NameOf((long)r["sys_owner"]!), since = Definition.Iso(r["sys_updated_at"]), state = (string?)r["sys_state"] });
        }
        return tasks;
    }

    private static readonly string[] Backwards = ["cancel", "withdraw", "reopen", "void", "archive"];

    /// <summary>Records of other people whose next step this person may take. A step that only ends or repeats the work keeps nobody waiting.</summary>
    private IEnumerable<Row> Deciding(string name, Entity e)
    {
        var states = e.Workflow!.Transitions.Where(t => person.Has(t.Value.Roles) && !Definition.Automatic(name, t.Key) && !Backwards.Any(t.Key.Contains)).SelectMany(t => t.Value.From).Distinct().ToList();
        if (states.Count == 0) return [];
        return db.Rows(new Sql($"SELECT * FROM {name} WHERE sys_waiting IS NULL AND sys_reverses IS NULL AND sys_owner <> ? AND ", person.Id).Add(Access.In("sys_state", [.. states])).Add(" AND ").Add(_access.Limit(name, "read"))
                .Add(" ORDER BY id").Add(db.Page(100)))
            .Where(r => Actions(name, r).Any(a => !Backwards.Any(a.Contains)));
    }

    private string NameOf(long id) => db.Rows(new Sql("SELECT name FROM sys_users WHERE id = ?", id)).Select(u => (string)u["name"]!).FirstOrDefault("");

    public List<object> Audit(string entity, long id)
    {
        Find(entity, id);
        var e = Definition.Of(entity);
        return db.Rows(new Sql("SELECT * FROM sys_audit WHERE entity = ? AND record_id = ? ORDER BY id DESC", entity, id).Add(db.Page(500))).Select(a => (object)new
        {
            at = Definition.Iso(a["at"]),
            username = a["username"],
            action = a["action"],
            changes = JsonSerializer.Deserialize<Dictionary<string, JsonElement>>((string)a["changes"]!)!
                .Where(c => !e.Fields.TryGetValue(c.Key, out var f) || _access.Readable(f)).ToDictionary(c => c.Key, c => c.Value),
        }).ToList();
    }

    /// <summary>The person has seen what lies in the same time and saves anyway.</summary>
    public bool Confirmed { get; init; }

    // --- changing ----------------------------------------------------------------------------------------------------------
    public Row Create(string entity, Dictionary<string, JsonElement> input)
    {
        _access.Require(Definition.Of(entity).Access["create"]);
        return Guarded(() =>
        {
            var (id, warnings) = Insert(entity, input);
            return After(entity, id, warnings);
        });
    }

    private (long Id, List<Reason> Warnings) Insert(string entity, Dictionary<string, JsonElement> input)
    {
        var e = Definition.Of(entity);
        var (row, warnings) = Checked(entity, e.Fields.ToDictionary(f => f.Key, f => Given(f.Value, f.Value.Default)), input, null, "create");
        var org = person.Org;
        foreach (var (n, f) in e.Fields)  // a line belongs to whoever has the record above it
        {
            if (!f.Cascade || row[n] is not long above) continue;
            var r = Find(f.To, above, "update", true);
            if (Locked(f.To, r)) throw new ApiError(409, "locked", "The record above is closed for changes.");
            org = (long?)r["sys_org"];
        }
        var now = Definition.Now();
        Stamp(row, org, now);
        if (e.Number != "") row["sys_number"] = Number(entity, e, row);
        if (RuleBook.Workflow(entity) is { } workflow) Place(row, workflow.Start(person.Username, now), workflow);
        var id = db.Insert(entity, ForDatabase(entity, row));
        if (e.Creates is { } only)  // some roles make only some records, for example a departure officer only departures
        {
            var checks = new Checks(db, _access, Name);
            var made = Plainly(entity, id)!;
            var may = e.Access["create"].Any(r => (r == "*" || person.Roles.Contains(r)) && (only.GetValueOrDefault(r) is not { } conditions
                || db.Count(new Sql($"FROM {entity} WHERE id = ? AND ", id).Add(_access.Where(entity, conditions, path => checks.Reach(entity, made, path)))) > 0));
            if (!may) throw ApiError.Forbidden();
        }
        Done(entity, id, "create", [], row);
        return (id, warnings);
    }

    /// <summary>A new record with the values of this one, moved to another start, with its lines. Every rule counts as for a new record. A line that is refused stays out,
    /// and the answer says which one and why.</summary>
    public Row Copy(string entity, long id, string start)
    {
        var e = Definition.Of(entity);
        if (e.Copies is not { } copying) throw ApiError.NotFound();
        _access.Require(e.Access["create"]);
        return Guarded(() =>
        {
            var old = Values(entity, Find(entity, id, "read"));
            if (old[copying.From] is not string was || !DateTime.TryParse(start, System.Globalization.CultureInfo.InvariantCulture, System.Globalization.DateTimeStyles.None, out var from))
            {
                throw ApiError.Invalid(new() { [copying.From] = "invalid" });
            }
            var by = from - DateTime.Parse(was, System.Globalization.CultureInfo.InvariantCulture);
            var (made, warnings) = Insert(entity, Moved(entity, old, by));
            var without = new List<object>();
            foreach (var line in copying.Lines)
            {
                var link = Definition.Of(line).Fields.First(f => f.Value.To == entity && f.Value.Cascade).Key;
                if (!person.Has(Definition.Of(line).Access["read"])) continue;
                foreach (var r in db.Rows(new Sql("SELECT *").Add(Visible(line, "read")).Add($" AND {link} = ? ORDER BY id", id)))
                {
                    var values = Moved(line, Values(line, r), by);
                    values[link] = JsonSerializer.SerializeToElement(made);
                    try
                    {
                        db.Transaction(() =>
                        {
                            _access.Require(Definition.Of(line).Access["create"]);
                            return Insert(line, values);
                        });
                    }
                    catch (ApiError x)
                    {
                        without.Add(new { entity = line, title = Named(line, r), message = x.Message, message_ar = x.Arabic, fields = x.Fields });
                    }
                }
            }
            Audited(entity, id, "copied", new() { ["to"] = new object?[] { null, made } });
            var item = After(entity, made, warnings);
            item["left_out"] = without;
            return item;
        });
    }

    /// <summary>What a person could enter again, with the times moved.</summary>
    private Dictionary<string, JsonElement> Moved(string entity, Row values, TimeSpan by)
    {
        var moved = new Dictionary<string, JsonElement>();
        foreach (var (n, f) in Definition.Of(entity).Fields)
        {
            if (!_access.Writable(f) || values.GetValueOrDefault(n) is not { } v) continue;
            if (f.Type is "date" or "datetime")
            {
                v = DateTime.Parse(v.ToString()!, System.Globalization.CultureInfo.InvariantCulture).Add(by).ToString(f.Type == "date" ? "yyyy-MM-dd" : "yyyy-MM-dd'T'HH:mm:ss", System.Globalization.CultureInfo.InvariantCulture);
            }
            moved[n] = JsonSerializer.SerializeToElement(v, Definition.Json);
        }
        return moved;
    }

    private void Stamp(Row row, long? org, string now)
    {
        row["sys_version"] = 1L;
        row["sys_owner"] = person.Id;
        row["sys_org"] = org;
        row["sys_created_at"] = row["sys_updated_at"] = Definition.Stored(now);
        row["sys_updated_by"] = person.Username;
    }

    public Row Update(string entity, long id, long version, Dictionary<string, JsonElement> input) => ByPerson(() =>
    {
        var before = Values(entity, Open(entity, id, version, "update"));
        var (row, warnings) = Checked(entity, before, input, id, "update");
        Store(entity, id, row, version);
        Done(entity, id, "update", before, row);
        return After(entity, id, warnings);
    });

    public void Delete(string entity, long id, long version) => ByPerson(() =>
    {
        Deleted(entity, id, version);
        return 0;
    });

    private void Deleted(string entity, long id, long version)
    {
        var before = Values(entity, Open(entity, id, version, "delete"));
        Judge(entity, before, "delete");
        foreach (var c in Definition.Of(entity).Children)
        {
            foreach (var child in db.Rows($"SELECT id FROM {c.Entity} WHERE {c.Field} = ?", id)) Audited(c.Entity, (long)child["id"]!, "delete", new() { ["with"] = new object?[] { null, $"{entity} {id}" } });
        }
        db.Run($"DELETE FROM {entity} WHERE id = ?", id);
        Done(entity, id, "delete", before, []);
        foreach (var (n, f) in Definition.Of(entity).Fields)
        {
            if (f.Numbered is not { } link || before[link] is not { } whole) continue;
            foreach (var (line, i) in db.Rows($"SELECT id, sys_version, {n} FROM {entity} WHERE {link} = ? ORDER BY {n}, id", whole).Select((x, i) => (x, i + 1L)))
            {
                if (Equals(line[n], i)) continue;
                Write(db, entity, (long)line["id"]!, new Row { [n] = i, ["sys_version"] = (long)line["sys_version"]! + 1, ["sys_updated_at"] = Definition.Stored(Definition.Now()), ["sys_updated_by"] = person.Username }, (long)line["sys_version"]!);
                Audited(entity, (long)line["id"]!, "update", new() { [n] = new object?[] { line[n], i } });
            }
        }
    }

    private static ApiError Conflict(Row? now = null) => now is null ? new(409, "conflict", "Somebody else has changed this record. Open it again.")
        : new(409, "conflict", $"{now["sys_updated_by"]} changed this record at {Definition.Clock(now["sys_updated_at"])}. Open it again.") { Arabic = $"غيّر {now["sys_updated_by"]} هذا السجل في {Definition.Clock(now["sys_updated_at"])}. افتحه من جديد." };

    private static ApiError Closed() => new(409, "locked", "This record is closed for changes.");

    private Row Open(string entity, long id, long version, string operation)
    {
        var r = Find(entity, id, operation, true);
        if ((long)r["sys_version"]! != version) throw Conflict(r);
        return ClosedAbove(entity, r, operation) || Locked(entity, r) ? throw Closed() : r;
    }

    /// <summary>Is the record above closed for changes? Some people may still replace a line, for example the driver of a trip that was approved.</summary>
    private bool ClosedAbove(string entity, Row r, string operation)
    {
        var e = Definition.Of(entity);
        foreach (var (n, f) in e.Fields)
        {
            if (!f.Cascade || r[n] is not long id || Plainly(f.To, id, true) is not { } above || !Locked(f.To, above)) continue;
            if (operation != "update" || e.ReplacedIn is not { } w || !person.Has(w.Roles) || !w.States.Contains((string?)above["sys_state"] ?? "")) return true;
        }
        return false;
    }

    private static Row Values(string entity, Row r) => Definition.Of(entity).Fields.ToDictionary(f => f.Key, f => Value(f.Value, r[f.Key]));

    private static Row ForDatabase(string entity, Row row)
    {
        var fields = Definition.Of(entity).Fields;
        return row.ToDictionary(x => x.Key, x => fields.TryGetValue(x.Key, out var f) ? Stored(f, x.Value) : x.Value);
    }

    private void Store(string entity, long id, Row row, long version)
    {
        var all = ForDatabase(entity, row);
        all["sys_version"] = version + 1;
        all["sys_updated_at"] = Definition.Stored(Definition.Now());
        all["sys_updated_by"] = person.Username;
        if (Write(db, entity, id, all, version) != 1) throw Conflict();
    }

    private static int Write(Database db, string entity, long id, Row row, long version) =>
        db.Run(new Sql($"UPDATE {entity} SET {string.Join(", ", row.Keys.Select(n => n + " = ?"))}", [.. row.Values]).Add(" WHERE id = ? AND sys_version = ?", id, version));

    /// <summary>The record with the new input: every value checked, dependent lists compared, worked-out values filled in, rules asked.</summary>
    private (Row Row, List<Reason> Warnings) Checked(string entity, Row before, Dictionary<string, JsonElement> input, long? id, string trigger, List<string>? step = null)
    {
        var e = Definition.Of(entity);
        var row = new Row(before);
        var errors = new Dictionary<string, string>();
        foreach (var (n, v) in input)
        {
            if (!e.Fields.TryGetValue(n, out var f))
            {
                errors[n] = "unknown";
            }
            else if (step is null ? !_access.Writable(f) : !step.Contains(n))
            {
                errors[n] = "not_permitted";
            }
            else
            {
                try
                {
                    row[n] = Given(f, v);
                }
                catch (FormatException)
                {
                    errors[n] = "invalid";
                }
            }
        }
        if (errors.Count > 0) throw ApiError.Invalid(errors);
        foreach (var (n, f) in e.Fields)
        {
            if (f.Series is { } series && row[n] is null or "")
            {
                row[n] = before[n];
                while (row[n] is null or "" || (before[n] is null or "" && db.Count(new Sql($"FROM {entity} WHERE {n} = ?", row[n])) > 0)) row[n] = series.Prefix + Next($"={series.Prefix}").ToString(System.Globalization.CultureInfo.InvariantCulture).PadLeft(series.Digits, '0');
            }
            if (f.Numbered is { } link && row[n] is null) row[n] = before[n] ?? (row[link] is long whole ? (long)db.Rows($"SELECT coalesce(max({n}), 0) + 1 AS v FROM {entity} WHERE {link} = ?", whole)[0]["v"]! : null);
        }
        row = new Row(Hooks.BeforeSave(entity, Worked(entity, Taken(entity, row, before, id is null)), person));
        var changed = e.Fields.Keys.Any(n => !Equals(row[n], before[n]));
        foreach (var (n, f) in e.Fields)
        {
            var code = Wrong(f, row[n]);
            if (code == "" && f.Type == "reference" && row[n] is not null && f.Take?.Always != true && (id is null || changed)) code = Choice(f, row, n, id is not null && Equals(row[n], before[n]));
            if (code != "") errors[n] = code;
        }
        foreach (var group in errors.Count > 0 ? [] : e.Unique.Concat(e.Fields.Where(f => f.Value.Unique).Select(f => new List<string> { f.Key })))
        {
            if (group.Any(n => row[n] is null)) continue;
            var q = new Sql($"FROM {entity} WHERE id <> ?", id ?? 0);
            foreach (var n in group) q.Add($" AND {n} = ?", Stored(e.Fields[n], row[n]));
            if (db.Count(q) > 0) errors[group[^1]] = "duplicate";
        }
        foreach (var by in Definition.All.Entities.Values.Where(x => x.NumberBy is not null && x.Fields[x.NumberBy.Link].To == entity).Select(x => x.NumberBy!.Format).Distinct())
        {
            // Two numbers must never be the same: not without the counter, not without the year, because the counter begins again with it, and not with the format of another record.
            if (row[by] is not string format || (id is not null && Equals(format, before[by]))) continue;
            if (!NumberFormat().IsMatch(format) || !Counter().IsMatch(format) || !format.Contains("{year}") || format.Length > 30) errors[by] = "number_format";
            else if (db.Count(new Sql($"FROM {entity} WHERE id <> ? AND {by} = ?", id ?? 0, format)) > 0) errors[by] = "duplicate";
        }
        if (errors.Count > 0) throw ApiError.Invalid(errors);
        var said = Judge(entity, row, trigger);
        foreach (var (n, v) in said?.Values ?? []) row[n] = Value(e.Fields[n], v);
        row = Worked(entity, row);
        errors = e.Fields.ToDictionary(f => f.Key, f => Wrong(f.Value, row[f.Key])).Where(x => x.Value != "").ToDictionary(x => x.Key, x => x.Value);
        if (errors.Count > 0) throw new ApiError(422, "validation", "A rule gives a value that is not valid.", errors);
        return (row, Warnings(said));
    }

    private string Choice(Field f, Row row, string name, bool same)
    {
        var q = same ? new Sql($"SELECT * FROM {f.To} WHERE 1 = 1") : new Sql("SELECT *").Add(Visible(f.To, "read"));
        // With offer_only the choices only shorten the list that is offered: checks refuse the others and say why.
        if (!same && !f.OfferOnly) foreach (var c in f.Choices.Where(c => !c.Compares())) q.Add(" AND ").Add(_access.Where(f.To, c)); // a choice of earlier stays valid until it is changed; checks say in words what does not fit together
        var target = db.Rows(q.Add(" AND id = ?", row[name])).FirstOrDefault();
        return target is null ? "not_found" : f.FilterBy.Any(x => !Equals(target[x.Value], row[x.Key])) ? "dependent" : "";
    }

    /// <summary>Values that come from the record a reference leads to, such as the seats of the version of a vehicle.</summary>
    private Row Taken(string entity, Row row, Row before, bool isNew)
    {
        foreach (var (n, f) in Definition.Of(entity).Fields)
        {
            if (f.Take is not { } take) continue;
            var link = take.From.Split('.')[0];
            if (take.Always ? !isNew && row[n] is not null && Equals(row[link], before[link]) : row[n] is not null) continue;
            row[n] = Value(f, new Checks(db, _access, Name).Reach(entity, row, take.From).Value);
        }
        return row;
    }

    private static Row Worked(string entity, Row given)
    {
        var row = new Row(given);
        var fields = Definition.Of(entity).Fields.Where(f => f.Value.Compute is not null).ToList();
        foreach (var _ in fields)  // a value can be worked out from another one
        {
            foreach (var (n, f) in fields)
            {
                if (f.Compute!.Op == "day")
                {
                    row[n] = row[f.Compute.Fields[0]] is { } time ? Value(f, Definition.Day(time)) : null;
                    continue;
                }
                if (f.Compute.Op == "minutes")
                {
                    row[n] = row[f.Compute.Fields[0]] is { } start && row[f.Compute.Fields[1]] is { } end ? Value(f, ((long)Math.Floor((Definition.Moment(end) - Definition.Moment(start)).TotalMinutes)).ToString()) : null;
                    continue;
                }
                var parts = f.Compute!.Fields.Select(p => row[p]?.ToString()).ToList();
                row[n] = parts.Contains(null) ? null : Value(f, Amounts.Rounded(parts.Select(p => p!).Aggregate((a, b) => Amounts.Calculate(f.Compute.Op, a, b)), f.Scale));
            }
        }
        return row;
    }

    private RuleResult? Judge(string entity, Row row, string trigger, bool approved = false)
    {
        if (!Definition.Of(entity).Rules) return null;
        var r = RuleBook.Decide(entity, Facts(entity, row), trigger, person.Roles, Definition.Today());
        if (r.Outcome == "invalid_input") throw new ApiError(422, "validation", "A rule needs more values.", null, r.Problems);
        if (r.Outcome == "deny" || (r.Outcome == "require_approval" && !approved && trigger is not ("create" or "update")))
        {
            throw new ApiError(422, "rule", r.Reasons[0].Message is { Length: > 0 } said ? said : "A business rule does not permit this.", null, r.Reasons.Select(x => x.Message));
        }
        return r;
    }

    private static List<Reason> Warnings(RuleResult? r) => r is null ? [] : r.Outcome == "require_approval" ? [.. r.Warnings, .. r.Reasons] : r.Warnings;

    /// <summary>The values of the record, and those that rules read from the records it refers to.</summary>
    private Row Facts(string entity, Row row)
    {
        var e = Definition.Of(entity);
        var facts = new Row(row);
        var found = new Dictionary<string, Row?>();
        foreach (var (name, place) in e.Sources)
        {
            var (link, field) = (place.Split('.')[0], place.Split('.')[1]);
            if (link == "settings")
            {
                facts[name] = (long)Preferences.Of(db, field, 0);
                continue;
            }
            var to = e.Fields[link].To;
            if (!found.ContainsKey(link)) found[link] = row[link] is long id ? Plainly(to, id) : null;
            facts[name] = found[link] is { } r ? Value(Definition.Of(to).Fields[field], r[field]) : null;
        }
        return facts;
    }

    [GeneratedRegex(@"\{number(?::([4-8]))?\}")]
    private static partial Regex Counter();

    [GeneratedRegex(@"\A[A-Za-z0-9/_.-]*(\{(year|month|number(:[4-8])?)\}[A-Za-z0-9/_.-]*)+\z")]
    private static partial Regex NumberFormat();

    /// <summary>The next number, for example TRP-2027-00001; or by the format in the record above, for example HPT-{year}-{number}, counted for each of them.</summary>
    private string Number(string entity, Entity e, Row row)
    {
        var today = Definition.Today();
        if (e.NumberBy is { } by)
        {
            var above = (long)row[by.Link]!;
            var format = Plainly(e.Fields[by.Link].To, above)![by.Format] as string ?? "";
            if (!NumberFormat().IsMatch(format) || !Counter().IsMatch(format) || format.Length > 30) throw new ApiError(422, "number_format", $"The number format \"{format}\" is not valid. An example: HPT-{{year}}-{{number}}.");
            var period = (format.Contains("{year}") ? today[..4] : "") + (format.Contains("{month}") ? today[5..7] : "");
            var dated = format.Replace("{year}", today[..4]).Replace("{month}", today[5..7]);
            while (true)  // after a change of the format a number could be there already
            {
                var next = Next($"{e.Number}#{above}#{period}").ToString(System.Globalization.CultureInfo.InvariantCulture);
                var number = Counter().Replace(dated, m => next.PadLeft(m.Groups[1].Success ? int.Parse(m.Groups[1].Value) : 6, '0'));
                if (db.Count(new Sql($"FROM {entity} WHERE sys_number = ?", number)) == 0) return number;
            }
        }
        var name = $"{e.Number}-{today[..4]}";
        return $"{name}-{Next(name):00000}";
    }

    private long Next(string name)
    {
        db.InsertNew("sys_numbers", new() { ["series"] = name, ["last_number"] = 0L }, "series");
        db.Run("UPDATE sys_numbers SET last_number = last_number + 1 WHERE series = ?", name);
        return (long)db.Row("SELECT last_number FROM sys_numbers WHERE series = ?", name)!["last_number"]!;
    }

    // --- workflow ----------------------------------------------------------------------------------------------------------
    private static void Place(Row row, WorkflowRecord flow, Workflow workflow)
    {
        var names = new List<string>();
        if (flow.Pending is { } p)
        {
            var t = workflow.Find(p.Action)!;
            foreach (var s in p.Steps.Where(s => s.Given.Count < s.Need).Take(t.Parallel ? int.MaxValue : 1)) names.AddRange(s.Delegates.Select(d => $"user:{d}").Prepend($"role:{s.Role}"));
            if (p.Escalated) names.Add($"role:{t.EscalateTo}");
        }
        row["sys_state"] = flow.State;
        row["sys_flow"] = JsonSerializer.Serialize(flow, Definition.Json);
        row["sys_waiting"] = names.Count == 0 ? null : $"|{string.Join("|", names.Distinct())}|";
    }

    /// <summary>What a step needs beside the version: a comment, another person, values for its fields, and whether employee number and code were checked.</summary>
    public sealed record StepInput(string Comment = "", string To = "", Dictionary<string, JsonElement>? Values = null, bool Proven = false, Row? Set = null, bool Automatic = false);

    /// <summary>Employee number and code are checked before the step and outside its transaction, so a wrong attempt stays counted. A step that is not possible anyway counts nothing.</summary>
    public bool Prove(string entity, long id, string action, long version, string comment, string number, string code)
    {
        if (Definition.Of(entity).Steps?.GetValueOrDefault(action)?.Code != true || RuleBook.Workflow(entity) is not { } workflow) return false;
        var r = Find(entity, id);
        if ((long)r["sys_version"]! != version || FlowOf(r) is not { } flow || (workflow.Find(action) is not null && !Mine(entity, r, Definition.Of(entity).Workflow!.Transitions[action]))) return false;
        try
        {
            workflow.Act(flow, action, person.Username, Acting(entity, action), Facts(entity, Values(entity, r)), comment, Definition.Now(), "");
        }
        catch (Refused)
        {
            return false;  // the step itself says why
        }
        Codes.Prove(db, person, number, code);
        return true;
    }

    /// <summary>The roles for a step. The workflow knows the roles of the blueprint; a right that was given or taken since counts first.</summary>
    private List<string> Acting(string entity, string action)
    {
        if (Definition.All.Rights is null || Definition.Of(entity).Workflow?.Transitions.GetValueOrDefault(action) is not { } way) return person.Roles;
        return person.Has(way.Roles) ? Definition.All.Roles.Keys.ToList() : [];
    }

    public Row Act(string entity, long id, string action, long version, StepInput given) => ByPerson(() =>
    {
        var r = Find(entity, id, "read", true);
        if ((long)r["sys_version"]! != version) throw Conflict(r);
        if (r["sys_reverses"] is not null) throw Closed();
        if (Definition.Of(entity).Workflow?.Transitions.GetValueOrDefault(action) is { } way && FlowOf(r)?.Pending is null && person.Has(way.Roles) && !Mine(entity, r, way))
        {
            throw ApiError.Forbidden("Only the person who created this record can do this.");
        }
        if (Definition.Automatic(entity, action)) throw new ApiError(409, "automatic", "The application does this step itself.");
        return After(entity, id, Step(entity, r, action, given));
    });

    /// <summary>Some roles do a step only for records that they created themselves.</summary>
    private bool Mine(string entity, Row r, Core.Step way) =>
        Equals(r["sys_owner"], person.Id) || Definition.Of(entity).OwnChanges is not { } own || way.Roles.Any(x => person.Roles.Contains(x) && !own.Contains(x));

    private List<Reason> Step(string entity, Row r, string action, StepInput given)
    {
        var workflow = RuleBook.Workflow(entity) ?? throw ApiError.NotFound();
        if (action == "delegate" && db.Row("SELECT id FROM sys_users WHERE username = ? AND active = ?", given.To, true) is null)
        {
            throw new ApiError(422, "validation", "This person does not exist.", new() { ["to"] = "not_found" });
        }
        var e = Definition.Of(entity);
        var id = (long)r["id"]!;
        var old = Values(entity, r);
        var values = new Row(old);
        foreach (var (n, v) in given.Set ?? []) values[n] = v;
        var now = Definition.Now();
        var flow = FlowOf(r) ?? workflow.Start(person.Username, now);
        var option = e.Steps?.GetValueOrDefault(action);
        // Fields of the step are read only when the step is possible at all, so the reason that matters comes first.
        var possible = e.Workflow!.Transitions.TryGetValue(action, out var way) && flow.Pending is null && way.From.Contains(flow.State) && (given.Automatic || person.Has(way.Roles));
        if (possible && option is not null)
        {
            var asked = given.Values ?? [];
            if (asked.Count > 0 || option.Fields.Count > 0) values = Checked(entity, values, asked, id, "update", option.Fields).Row;
            var missing = option.Required.Where(n => values[n] is null).ToDictionary(n => n, _ => "required");
            if (missing.Count > 0) throw ApiError.Invalid(missing);
            if (option.Opens is { } o && new Checks(db, _access, Name).Reach(entity, ForDatabase(entity, values), o.Before).Value is { } start)
            {
                var opens = Definition.Moved(start, -Preferences.Of(db, o.Setting, o.Minutes));
                if (string.CompareOrdinal(Definition.Stored(now), opens) < 0) throw new ApiError(409, "too_early", $"This is possible from {Definition.Clock(opens)} on.");
            }
        }
        var said = workflow.Find(action) is { } step ? Judge(entity, values, action, step.Steps.Length > 0) : null;
        WorkflowRecord next;
        try
        {
            next = workflow.Act(flow, action, person.Username, given.Automatic ? Definition.All.Roles.Keys.ToList() : Acting(entity, action), Facts(entity, values), given.Comment, now, given.To);
        }
        catch (Refused x)
        {
            throw new ApiError(x.Code is "not_permitted" or "same_person" ? 403 : 409, x.Code, given.Automatic ? $"{e.Label} {Named(entity, r)}: {Said[x.Code]}" : Said[x.Code]);
        }
        if (option?.Code == true && !given.Proven) throw new ApiError(422, "wrong_code", "Enter your employee number and your authentication code.", new() { ["code"] = "required" });
        var set = values.Where(x => !Equals(x.Value, old[x.Key])).ToDictionary(x => x.Key, x => x.Value);
        foreach (var (n, v) in said?.Values ?? []) set[n] = Value(e.Fields[n], v);
        if (next.State != flow.State && e.Steps?.GetValueOrDefault(flow.Pending?.Action ?? action) is { } done)
        {
            foreach (var n in done.Clear) set[n] = null;
            if (done.Stamp.At is { Length: > 0 } at) set[at] = now;
            if (done.Stamp.By is { Length: > 0 } by) set[by] = person.Username;
            if (done.Stamp.Note is { Length: > 0 } note) set[note] = given.Comment is { Length: > 0 } said_ ? Short(said_, e.Fields[note].Length) : null;
        }
        var before = new Row(old) { ["sys_state"] = flow.State };
        var after = new Row(old) { ["sys_state"] = next.State };
        foreach (var (n, v) in set) after[n] = v;
        foreach (var (n, v) in Worked(entity, after)) if (n != "sys_state" && !Equals(after[n], v)) set[n] = after[n] = v;
        Place(set, next, workflow);
        Store(entity, id, set, (long)r["sys_version"]!);
        foreach (var (child, down) in e.Steps?.GetValueOrDefault(action)?.Below ?? [])  // the same step for the lines below, where it is possible
        {
            var link = Definition.Of(child).Fields.First(f => f.Value.To == entity && f.Value.Cascade).Key;
            var from = Definition.Of(child).Workflow!.Transitions[down].From;
            foreach (var line in db.Rows($"SELECT * FROM {child} WHERE {link} = ? ORDER BY id", id))
            {
                if (from.Contains((string?)line["sys_state"] ?? "")) Step(child, line, down, new StepInput(given.Comment, Automatic: true));
            }
        }
        foreach (var w in option?.Records ?? []) if (next.State != flow.State) Wrote(w, entity, id, r, action, flow.State, next.State, after, given.Comment, now);
        Done(entity, id, action, before, after, given.Comment);
        return Warnings(said);
    }

    /// <summary>The row that a step writes into a table of its own, such as the decision of an officer. Nobody changes it afterwards unless the blueprint permits it.</summary>
    private void Wrote(Written w, string entity, long id, Row r, string action, string from, string to, Row after, string comment, string now)
    {
        var e = Definition.Of(w.Entity);
        var row = e.Fields.ToDictionary(f => f.Key, f => Value(f.Value, Definition.Plain(f.Value.Default)));
        row[w.Link] = id;
        foreach (var (n, v) in w.Values)
        {
            var text = Definition.Plain(v)?.ToString();
            object? said = text switch
            {
                "$now" => now, "$person" => person.Username, "$name" => person.Name, "$device" => person.Device, "$comment" => comment == "" ? null : comment, "$action" => action, "$from" => from, "$to" => to,
                _ when text?.StartsWith("$field.", StringComparison.Ordinal) == true => new Checks(db, _access, Name).Reach(entity, new Row(ForDatabase(entity, after)) { ["id"] = id }, text[7..]).Value,
                _ => Definition.Plain(v),
            };
            row[n] = said is string s && e.Fields[n].Type == "text" ? Short(s, e.Fields[n].Length) : Value(e.Fields[n], said);
        }
        row = Worked(w.Entity, row);
        if (e.Fields.FirstOrDefault(f => Wrong(f.Value, row[f.Key]) != "") is { Key: { } wrong }) throw new InvalidOperationException($"{w.Entity}.{wrong}: the step {entity}.{action} gives no valid value.");
        Stamp(row, (long?)r["sys_org"], now);
        if (e.Number != "") row["sys_number"] = Number(w.Entity, e, row);
        if (RuleBook.Workflow(w.Entity) is { } workflow) Place(row, workflow.Start(person.Username, now), workflow);
        Audited(w.Entity, db.Insert(w.Entity, ForDatabase(w.Entity, row)), "create", new(row.Where(x => e.Fields.ContainsKey(x.Key) && x.Value is not null).ToDictionary(x => x.Key, x => (object?)new[] { null, x.Value })));
    }

    private static string Short(string text, int most) => most > 0 && text.Length > most ? text[..most] : text;

    private string Name(string entity, long id) => Plainly(entity, id) is { } r ? Named(entity, r) : $"#{id}";

    /// <summary>Steps of the records above that this change makes, for example the departure of a trip when a station records it.</summary>
    private void Moves(string entity, long id, string action)
    {
        var e = Definition.Of(entity);
        foreach (var m in e.Moves ?? [])
        {
            if (m.On != action || Plainly(entity, id) is not { } line || line[m.Link] is not long above) continue;
            Sql All(Sql from, List<Condition> conditions) => from.Add(" AND ").Add(_access.Where(entity, conditions, path => new Checks(db, _access, Name).Reach(entity, line, path)));
            if (db.Count(All(new Sql($"FROM {entity} WHERE id = ?", id), m.When)) == 0) continue;
            var to = e.Fields[m.Link].To;
            var r = Plainly(to, above, true)!;
            if (m.UnlessStates.Contains((string?)r["sys_state"] ?? "")) continue;
            if (m.Every.Count > 0 && db.Count(All(new Sql($"FROM {entity} WHERE {m.Link} = ?", above), m.Among ?? [])) != db.Count(All(new Sql($"FROM {entity} WHERE {m.Link} = ?", above), [.. m.Among ?? [], .. m.Every]))) continue;
            var set = m.Set.ToDictionary(x => x.Key, x => Value(e.Fields[x.Value], line[x.Value])).Where(x => !m.SetFilled || x.Value is not null).ToDictionary(x => x.Key, x => x.Value);
            if (m.Action != "") Step(to, r, m.Action, new StepInput(Set: set, Automatic: true));
            else Copied(to, r, set);
        }
    }

    /// <summary>Values of a line go into the record above without a step of its workflow, for example a corrected time.</summary>
    private void Copied(string entity, Row r, Row set)
    {
        var before = Values(entity, r);
        var after = new Row(before);
        foreach (var (n, v) in set) after[n] = v;
        after = Worked(entity, after);
        var errors = Definition.Of(entity).Fields.ToDictionary(f => f.Key, f => Wrong(f.Value, after[f.Key])).Where(x => x.Value != "").ToDictionary(x => x.Key, x => x.Value);
        if (errors.Count > 0) throw ApiError.Invalid(errors);
        if (before.All(x => Equals(x.Value, after[x.Key]))) return;
        Store(entity, (long)r["id"]!, after, (long)r["sys_version"]!);
        Done(entity, (long)r["id"]!, "total", before, after);
    }

    /// <summary>Records from the time before their table got a workflow begin it now, as if the person who made them had just handed them in.</summary>
    public static void Adopt(Database db)
    {
        foreach (var (entity, e) in Definition.All.Entities)
        {
            if (e.Workflow is null || RuleBook.Workflow(entity) is not { } workflow) continue;
            foreach (var r in db.Rows($"SELECT r.id, u.username FROM {entity} r LEFT JOIN sys_users u ON u.id = r.sys_owner WHERE r.sys_flow IS NULL AND r.sys_reverses IS NULL ORDER BY r.id"))
            {
                var set = new Row();
                Place(set, workflow.Start((string?)r["username"] ?? "", Definition.Now()), workflow);
                db.Run($"UPDATE {entity} SET sys_state = ?, sys_flow = ?, sys_waiting = ? WHERE id = ? AND sys_flow IS NULL", set["sys_state"], set["sys_flow"], set["sys_waiting"], r["id"]);
            }
        }
    }

    private bool Reversible(string entity, Row r) =>
        Definition.Of(entity).Reversal is { } v && r["sys_state"] is string s && v.States.Contains(s) && r["sys_reverses"] is null && person.Has(v.Roles)
        && db.Row($"SELECT id FROM {entity} WHERE sys_reverses = ?", r["id"]) is null;

    /// <summary>Corrects a posted record by a second one with the opposite amounts. The posted record itself never changes.</summary>
    public Row Reverse(string entity, long id, string comment) => ByPerson(() =>
    {
        var r = Find(entity, id, "read", true);
        if (!Reversible(entity, r)) throw new ApiError(409, "not_reversible", "This record cannot be reversed, or it is reversed already.");
        if (string.IsNullOrWhiteSpace(comment)) throw new ApiError(409, "comment", Said["comment"]);
        var e = Definition.Of(entity);
        var made = Values(entity, r);
        foreach (var n in e.Reversal!.Negate) if (made[n] is { } v) made[n] = Value(e.Fields[n], Amounts.Calculate("multiply", v.ToString()!, "-1"));
        Stamp(made, (long?)r["sys_org"], Definition.Now());
        made["sys_state"] = r["sys_state"];
        made["sys_reverses"] = id;
        if (e.Number != "") made["sys_number"] = Number(entity, e, made);
        var other = db.Insert(entity, ForDatabase(entity, made));
        Done(entity, other, "reverse", [], made, comment);
        Audited(entity, id, "reversed", new() { ["by"] = new object?[] { null, other } });
        return After(entity, other);
    });

    /// <summary>Only a record that waits for a decision or stands in a state with a time limit can move by itself. All others, such as the archive, stay untouched.</summary>
    private static List<Row> Moving(Database db, string entity, Flow flow)
    {
        var limited = flow.States.Where(s => s.Value.Hours > 0).Select(s => (object?)s.Key).ToList();
        var waiting = db.Rows($"SELECT id FROM {entity} WHERE sys_waiting IS NOT NULL ORDER BY id");
        return limited.Count == 0 ? waiting
            : [.. waiting, .. db.Rows(new Sql($"SELECT id FROM {entity} WHERE sys_waiting IS NULL AND ").Add(Access.In("sys_state", limited)).Add(" ORDER BY id"))];
    }

    /// <summary>What happens when nobody acts in time: escalations, time limits, old sessions. Runs regularly.</summary>
    public static int Tick(Database db)
    {
        var count = 0;
        foreach (var (name, e) in Definition.All.Entities)
        {
            if (e.Workflow is null) continue;
            var workflow = RuleBook.Workflow(name)!;
            foreach (var one in Moving(db, name, e.Workflow))
            {
                count += db.Transaction(() =>
                {
                    var r = db.Row($"SELECT * FROM {db.Locked(name)} WHERE id = ?{db.Lock}", one["id"]);
                    if (r is null) return 0;
                    var flow = FlowOf(r)!;
                    var now = Definition.Now();
                    var next = workflow.Tick(flow, now);
                    if (next.History.Count == flow.History.Count) return 0;
                    var version = (long)r["sys_version"]!;
                    var set = new Row { ["sys_version"] = version + 1, ["sys_updated_at"] = Definition.Stored(now), ["sys_updated_by"] = "system" };
                    Place(set, next, workflow);
                    Write(db, name, (long)r["id"]!, set, version);
                    db.Run("INSERT INTO sys_audit (at, username, entity, record_id, action, changes) VALUES (?, 'system', ?, ?, ?, ?)", Definition.Stored(now), name, r["id"],
                        next.History[^1].Action, JsonSerializer.Serialize(new { sys_state = new[] { flow.State, next.State } }));
                    return 1;
                });
            }
        }
        db.Run("DELETE FROM sys_sessions WHERE expires < ?", Definition.Stored(Definition.Now()));
        db.Run("DELETE FROM sys_requests WHERE at < ?", Definition.Stored(Definition.Now(-7 * 86400)));
        return count;
    }

    // --- after a change ----------------------------------------------------------------------------------------------------
    private void Done(string entity, long id, string action, Row before, Row after, string comment = "")
    {
        var e = Definition.Of(entity);
        var changes = new Row();
        if (comment != "") changes["comment"] = new object?[] { null, comment };
        foreach (var n in e.Fields.Keys.Prepend("sys_state"))
        {
            var (old, now) = (before.GetValueOrDefault(n), after.GetValueOrDefault(n));
            if (!Equals(old, now)) changes[n] = new[] { old, now };
        }
        if (action is not ("delete" or "total")) Inside(entity, id);
        // A total can move the period of a record, such as the times of its legs; then it counts as a change of the record.
        var shifted = action == "total" && Periods(entity).Any(n => !Equals(before.GetValueOrDefault(n), after.GetValueOrDefault(n)));
        var (checking, below) = (shifted ? "update" : action, new List<(Over Over, string Entity, long Id)>());
        if (_later is not null)
        {
            if (action is "create" or "update") _later.Saved(entity, id, action, before);
            foreach (var t in e.Totals) foreach (var above in new[] { before.GetValueOrDefault(t.Link), after.GetValueOrDefault(t.Link) }.OfType<long>()) _later.Sums.Add((t.Entity, above));
        }
        else if (checking is not ("delete" or "total"))
        {
            var checks = new Checks(db, _access, Name);
            checks.Run(entity, id, checking, before, after);
            Overridden(checks);
            var moved = action == "create" || shifted || (e.Bookings ?? []).Any(b => new[] { b.Resource, b.From, b.To }.Any(n => !Equals(before.GetValueOrDefault(n), after.GetValueOrDefault(n))));
            below = new Bookings(db).Check(entity, id, checking, moved, Confirmed, (n, i) => Plainly(n, i) is { } r ? Named(n, r) : $"#{i}", (n, i) => May(n, i, "read"));
        }
        Audited(entity, id, action, changes);
        foreach (var t in _later is null ? e.Totals : [])
        {
            foreach (var above in new[] { before.GetValueOrDefault(t.Link), after.GetValueOrDefault(t.Link) }.OfType<long>().Distinct()) Sum(t.Entity, above);
        }
        foreach (var note in Definition.All.Notifications) if (note.Event == $"{entity}.{action}") Notify(note, entity, id, comment);
        foreach (var (over, table, one) in below) Notify(new Note("", over.Roles, over.Text, over.TextAr, over.People), table, one);
        Moves(entity, id, action);
        Hooks.AfterSave(entity, id, action, person);
    }

    /// <summary>The fields that hold the period of a booking of this record or of a line below it.</summary>
    private static List<string> Periods(string entity) => Definition.All.Entities.SelectMany(e => (e.Value.Bookings ?? [])
        .Where(b => b.PeriodOf == "" ? e.Key == entity : e.Value.Fields[b.PeriodOf].To == entity).SelectMany(b => new[] { b.From, b.To })).Distinct().ToList();

    private void Overridden(Checks checks)
    {
        foreach (var (table, line, key) in checks.Overridden.Distinct()) Audited(table, line, "overridden", new() { ["check"] = new object?[] { null, key } });
    }

    private void Sum(string entity, long id)
    {
        var r = Plainly(entity, id, true);
        if (r is null) return;
        var e = Definition.Of(entity);
        var before = Values(entity, r);
        var after = new Row(before);
        var read = new Dictionary<(string, string), List<Row>>();  // the lines below, read once for all totals
        foreach (var (n, f) in e.Fields)
        {
            if (f.Rollup is not { } x) continue;
            if (!read.TryGetValue((x.Entity, x.Link), out var rows))
            {
                var columns = e.Fields.Values.Where(g => g.Rollup is { } y && y.Entity == x.Entity && y.Link == x.Link).SelectMany(g => new[] { g.Rollup!.Fn == "count" ? null : g.Rollup.Field, g.Rollup.Filled }).OfType<string>().Distinct();
                read[(x.Entity, x.Link)] = rows = db.Rows($"SELECT {string.Join(", ", columns.Prepend("id"))} FROM {x.Entity} WHERE {x.Link} = ?", id).ToList();
            }
            var lines = rows.Where(l => x.Filled is null || l[x.Filled] is not (null or DBNull or "")).Select(l => l[x.Fn == "count" ? "id" : x.Field!]).ToList();
            if (x.Fn is "min" or "max")  // the first or the last day or time
            {
                var times = lines.Select(l => (string?)Value(Definition.Of(x.Entity).Fields[x.Field!], l)).OfType<string>().Order(StringComparer.Ordinal).ToList();
                after[n] = times.Count == 0 ? null : x.Fn == "min" ? times[0] : times[^1];
                continue;
            }
            var sum = x.Fn == "count" ? lines.Count.ToString()
                : lines.Select(l => RuleRuntime.Canonical("number", l) ?? "0").Aggregate("0", (a, b) => Amounts.Calculate("add", a, b));
            after[n] = Value(f, Amounts.Rounded(sum, f.Scale));
        }
        after = Worked(entity, after);
        if (e.Fields.Keys.All(n => Equals(before[n], after[n]))) return;
        foreach (var (n, f) in e.Fields)
        {
            if (Wrong(f, after[n]) is { Length: > 0 } code) throw new ApiError(422, "validation", "The total of the record above would not be valid.", new() { [n] = code });
        }
        Store(entity, id, after, (long)r["sys_version"]!);
        Done(entity, id, "total", before, after);
    }

    private void Audited(string entity, long? id, string action, Row changes) =>
        db.Run("INSERT INTO sys_audit (at, username, entity, record_id, action, changes) VALUES (?, ?, ?, ?, ?, ?)", Definition.Stored(Definition.Now()), person.Username, entity, id, action,
            JsonSerializer.Serialize(changes, Definition.Json));

    /// <summary>Everybody who has one of the roles, or is named in the record, and may see it gets the message.</summary>
    private void Notify(Note note, string entity, long id, string comment = "")
    {
        var row = Plainly(entity, id);
        if (row is null) return;
        var checks = new Checks(db, _access, Name);
        var (named, owner) = (new HashSet<string>(StringComparer.OrdinalIgnoreCase), (object?)null);
        foreach (var who in note.People ?? [])
        {
            if (who.Creator) owner = row["sys_owner"];
            else if (who.Via?.Split('.') is [var child, var link]) foreach (var line in db.Rows($"SELECT * FROM {child} WHERE {link} = ?", id)) named.Add(checks.Reach(child, line, who.Field).Value as string ?? "");
            else named.Add(checks.Reach(entity, row, who.Field).Value as string ?? "");
        }
        // Only accounts that can be meant are looked at, so that a step stays quick in an organisation with many accounts.
        var all = new Sql("SELECT id, username FROM sys_users WHERE active = ?", true);
        if (!note.Roles.Contains("*"))
        {
            all.Add(" AND (id = ?", owner ?? 0L);
            foreach (var name in named.Where(n => n != "")) all.Add(" OR username = ?", name);
            foreach (var role in Definition.All.Roles.Where(r => r.Value.Includes.Exists(note.Roles.Contains))) all.Add(" OR id IN (SELECT member FROM sys_user_roles WHERE role = ?)", role.Key);
            all.Add(")");
        }
        foreach (var u in db.Rows(all.Add(" ORDER BY id")))
        {
            var (to, meant) = ((long)u["id"]!, Equals(u["id"], owner) || named.Contains((string)u["username"]!));
            if (to == person.Id || (!meant && note.Roles.Count == 0)) continue;
            var other = Person.Load(db, to);
            if (other is null || !(meant || other.Has(note.Roles)) || !new Records(db, other).May(entity, id, "read")) continue;
            db.Run("INSERT INTO sys_notes (member, at, entity, record_id, message, message_ar, seen) VALUES (?, ?, ?, ?, ?, ?, ?)", to, Definition.Stored(Definition.Now()), entity, id,
                checks.Said(entity, row, note.Text, comment), checks.Said(entity, row, note.TextAr, comment, true), false);
        }
    }

    // --- alerts ------------------------------------------------------------------------------------------------------------
    /// <summary>Opens an alert for each record that meets its conditions, once, and closes it when they no longer hold. Runs every minute.</summary>
    public static int Watch(Database db)
    {
        var count = 0;
        var nobody = new Person(0, "system", "system", false, false, null, [], [], []);
        var records = new Records(db, nobody);
        foreach (var a in Definition.All.Alerts ?? [])
        {
            var due = db.Rows(new Sql($"SELECT id FROM {a.Entity} WHERE ").Add(records._access.Where(a.Entity, a.Where))).Select(r => (long)r["id"]!).ToHashSet();
            var open = db.Rows("SELECT record_id FROM sys_alerts WHERE name = ? AND closed_at IS NULL", a.Key).Select(r => (long)r["record_id"]!).ToHashSet();
            var now = Definition.Stored(Definition.Now());
            foreach (var id in due.Except(open).Order())
            {
                count += db.Transaction(() =>
                {
                    if (!db.InsertNew("sys_alerts", new() { ["name"] = a.Key, ["record_id"] = id, ["opened_at"] = now, ["closed_at"] = null }, "name", "record_id")
                        && db.Run("UPDATE sys_alerts SET opened_at = ?, closed_at = NULL WHERE name = ? AND record_id = ? AND closed_at IS NOT NULL", now, a.Key, id) == 0) return 0;
                    records.Notify(new Note("", a.Roles, a.Text, a.TextAr, a.People), a.Entity, id);
                    return 1;
                });
            }
            foreach (var id in open.Except(due)) count += db.Run("UPDATE sys_alerts SET closed_at = ? WHERE name = ? AND record_id = ? AND closed_at IS NULL", now, a.Key, id);
        }
        return count;
    }

    /// <summary>The open alerts about records that this person may see.</summary>
    public List<object> Alerts()
    {
        var found = new List<object>();
        foreach (var a in Definition.All.Alerts ?? [])
        {
            if (!person.Has(a.Roles)) continue;
            foreach (var r in db.Rows(new Sql($"SELECT t.*, w.opened_at AS sys_opened FROM {a.Entity} t JOIN sys_alerts w ON w.record_id = t.id AND w.name = ? AND w.closed_at IS NULL WHERE t.id IN (SELECT id FROM {a.Entity} WHERE ", a.Key)
                         .Add(_access.Limit(a.Entity, "read")).Add(")").Add($" ORDER BY w.opened_at DESC, t.id{db.Page(100)}")))
            {
                found.Add(new { key = a.Key, label = a.Label, label_ar = a.LabelAr, entity = a.Entity, id = r["id"], title = Named(a.Entity, r), since = Definition.Iso(r["sys_opened"]) });
            }
        }
        return found;
    }

    /// <summary>Changing, deleting and deciding belong to people. The assistant only makes new records.</summary>
    private T ByPerson<T>(Func<T> job) => person.Assistant ? throw ApiError.ForPeople() : Guarded(job);

    private T Guarded<T>(Func<T> job)
    {
        try
        {
            return db.Transaction(job);
        }
        catch (DbException e) when (Database.Broken(e) == "unique")
        {
            throw new ApiError(422, "validation", "The same record exists already.", null, ["duplicate"]);
        }
        catch (DbException e) when (Database.Broken(e) == "reference")
        {
            throw new ApiError(409, "in_use", "Other records need this one, so it stays.");
        }
    }

    // --- tables as files ---------------------------------------------------------------------------------------------------
    public string Export(string entity, Ask ask)
    {
        var e = Definition.Of(entity);
        var names = e.Fields.Where(f => _access.Readable(f.Value)).Select(f => f.Key).ToList();
        IEnumerable<object?> Start(object? id, object? number, object? state) => new[] { (true, id), (e.Number != "", number), (e.Workflow is not null, state) }.Where(x => x.Item1).Select(x => x.Item2);
        var text = new System.Text.StringBuilder(Csv.Line(Start("id", "number", "state").Concat(names)));
        foreach (var part in db.Rows(new Sql("SELECT *").Add(Asked(entity, ask, false)).Add(Order(entity, ask)).Add(db.Page(50000))).Chunk(500))
        {
            foreach (var r in Shown(entity, [.. part]))
            {
                text.Append(Csv.Line(Start(r["id"], r["number"], r["state"]).Concat(names.Select(n =>
                    ((Row)r[e.Fields[n].Type == "reference" ? "labels" : "values"]!).GetValueOrDefault(n)))));
            }
        }
        Audited(entity, null, "export", []);
        return text.ToString();
    }

    private const int Most = 50000;

    /// <summary>The rows, columns and order of the screen as a table for a file, within the same limits.</summary>
    public Table TableOf(string entity, Ask ask, List<string> columns, bool arabic, string report)
    {
        var e = Definition.Of(entity);
        var from = Asked(entity, ask, false);
        var total = db.Count(from);
        if (total > Most) throw new ApiError(422, "too_many", $"The table has more than {Most} rows. Use a filter.");
        var names = columns.Count > 0 ? columns.Distinct().ToList() : e.Screen.Columns.Where(n => _access.Readable(e.Fields[n])).ToList();
        if (names.Any(n => !e.Fields.TryGetValue(n, out var f) || !_access.Readable(f))) throw ApiError.Forbidden("You may not see a field of this report.");
        string Label(string english, string other) => arabic && other != "" ? other : english;
        string State(object? s) => s is string { Length: > 0 } key ? e.Workflow!.States.TryGetValue(key, out var known) ? Label(known.Label, known.LabelAr) : key : "";
        var about = new List<string>();
        foreach (var c in ask.Filter)
        {
            string Part(string n) => c.TryGetProperty(n, out var p) ? p.ValueKind == JsonValueKind.Array ? string.Join(", ", p.EnumerateArray().Select(x => Definition.Plain(x))) : Definition.Plain(p)?.ToString() ?? "" : "";
            var f = e.Fields.GetValueOrDefault(Part("field"));
            var value = Part("value");
            if (f?.Type == "reference" && long.TryParse(value, out var to)) value = Name(f.To, to);
            else if (f is null) value = string.Join(", ", value.Split(", ").Select(State));
            else if (f.Type == "datetime" && value != "") value = Definition.Clock(value);
            about.Add($"{(f is null ? Label("State", "الحالة") : Label(f.Label, f.LabelAr))} {Part("op").Replace("is_not_empty", "≠ –").Replace("is_empty", "= –").Replace("contains", "~")} {value}".TrimEnd());
        }
        if (ask.Text.Trim() != "") about.Add($"{Label("Search", "بحث")}: {ask.Text.Trim()}");
        var rows = new List<object?[]>();
        foreach (var part in db.Rows(new Sql("SELECT *").Add(from).Add(Order(entity, ask)).Add(db.Page(Most))).Chunk(500))
        {
            foreach (var r in Shown(entity, [.. part]))
            {
                var (values, labels) = ((Row)r["values"]!, (Row)r["labels"]!);
                rows.Add([.. e.Number != "" ? new[] { r["number"] } : [], .. names.Select(n => Cell(e.Fields[n], values[n], labels.GetValueOrDefault(n), arabic)), .. e.Workflow is not null ? new object?[] { State(r["state"]) } : []]);
            }
        }
        var title = report != "" && Definition.All.Reports.TryGetValue(report, out var known) ? Label(known.Label, known.LabelAr) : Label(e.Plural, e.PluralAr);
        var made = Made(title, about, rows.Count, arabic,
            [.. e.Number != "" ? new[] { new Column(Label("Number", "الرقم"), "text") } : [], .. names.Select(n => new Column(Label(e.Fields[n].Label, e.Fields[n].LabelAr), KindOf(e.Fields[n]), e.Fields[n].Scale)),
                .. e.Workflow is not null ? new[] { new Column(Label("State", "الحالة"), "text") } : []], rows);
        Audited(entity, null, "export", new() { ["report"] = new object?[] { null, title }, ["filter"] = new object?[] { null, string.Join("; ", about) }, ["rows"] = new object?[] { null, rows.Count } });
        return made;
    }

    /// <summary>A worked-out report as a table for a file.</summary>
    public Table TableOf(string key, bool arabic, Dictionary<string, JsonElement> scope)
    {
        var r = Known(key);
        if (r.Chart == "list") return TableOf(r.Entity, new Ask([], "", r.Sort ?? "", r.Descending ? "desc" : "asc", 0, 0, new Behind(key, "", scope)), r.Columns ?? [], arabic, key);
        var got = JsonSerializer.SerializeToElement(Report(key, scope), Definition.Json).GetProperty("rows").EnumerateArray().ToList();
        var e = Definition.Of(r.Entity);
        string Label(string english, string other) => arabic && other != "" ? other : english;
        var f = r.By is null ? e.Fields.GetValueOrDefault(r.GroupBy) : null;
        var scale = r.Measure is "count" or "days" or "person_days" ? 0 : r.Measure == "average" ? 2 : e.Fields[r.Field].Scale;
        if (r.Measure == "days")
        {
            var states = e.Workflow!.States;
            var days = got.Select(x => new object?[] { x.GetProperty("label").GetString(), states.TryGetValue(x.GetProperty("state").GetString()!, out var s) ? Label(s.Label, s.LabelAr) : x.GetProperty("state").GetString(), x.GetProperty("value").GetString() }).ToList();
            Audited(r.Entity, null, "export", new() { ["report"] = new object?[] { null, key }, ["rows"] = new object?[] { null, days.Count } });
            return Made(Label(r.Label, r.LabelAr), [], days.Count, arabic, [new Column(Label(e.Label, e.LabelAr), "text"), new Column(Label("State", "الحالة"), "text"), new Column(Label("Days", "الأيام"), "number")], days);
        }
        if (r.Measure == "person_days")
        {
            string? Number(JsonElement x, string n) => x.GetProperty(n) is { ValueKind: JsonValueKind.Number } v ? v.GetRawText() : null;
            var people = got.Select(x => new object?[] { x.GetProperty("label").GetString(), x.GetProperty(arabic ? "kind_ar" : "kind").GetString(), Number(x, "value"), Number(x, "allowed"), Number(x, "left") }).ToList();
            Audited(r.Entity, null, "export", new() { ["report"] = new object?[] { null, key }, ["rows"] = new object?[] { null, people.Count } });
            return Made($"{Label(r.Label, r.LabelAr)} {YearOf(scope)}", [], people.Count, arabic, [new Column(Label("Person", "الشخص"), "text"), new Column(Label("Kind", "النوع"), "text"), new Column(Label("Days", "الأيام"), "number"),
                new Column(Label("Allowed in the year", "المسموح في السنة"), "number"), new Column(Label("Left", "المتبقي"), "number")], people);
        }
        object? Group(JsonElement x)
        {
            var group = Definition.Plain(x.GetProperty("group"));
            if (r.GroupBy == "sys_state" && group is string s && e.Workflow!.States.TryGetValue(s, out var state)) return Label(state.Label, state.LabelAr);
            return f is null || f.Type == "reference" ? x.GetProperty("label").GetString() : Cell(f, Value(f, group), null, arabic);
        }
        var rows = got.Select(x => new[] { Group(x), x.GetProperty("value").GetString() }).ToList();
        Audited(r.Entity, null, "export", new() { ["report"] = new object?[] { null, key }, ["rows"] = new object?[] { null, rows.Count } });
        return Made(Label(r.Label, r.LabelAr), [], rows.Count, arabic,
            [new Column(r.By is not null ? Label(e.Fields[r.GroupBy].Label, e.Fields[r.GroupBy].LabelAr) : f is null ? Label(r.GroupBy == "" ? "Total" : "State", r.GroupBy == "" ? "المجموع" : "الحالة") : Label(f.Label, f.LabelAr), f is null ? "text" : KindOf(f), f?.Scale ?? 0),
                new Column(r.Field == "" ? Label("Number", "العدد") : Label(e.Fields[r.Field].Label, e.Fields[r.Field].LabelAr), "number", scale)], rows);
    }

    private Table Made(string title, List<string> about, int count, bool arabic, List<Column> columns, List<object?[]> rows)
    {
        // Totals of the amounts stand below the table, as on the screen the number of rows does.
        var now = $"{Definition.Clock(Definition.Now())} · {person.Name}";
        return new Table(title, [(arabic ? "أُنشئ: " : "Made: ") + now, .. about.Count > 0 ? [(arabic ? "التصفية: " : "Filter: ") + string.Join("; ", about)] : Array.Empty<string>(),
            (arabic ? "عدد الصفوف: " : "Rows: ") + count], columns, rows, arabic);
    }

    private static string KindOf(Field f) => f.Values.Count > 0 ? "text" : f.Type switch { "integer" or "decimal" => "number", "date" or "datetime" => f.Type, _ => "text" };

    private static object? Cell(Field f, object? v, object? label, bool arabic)
    {
        if (v is null) return null;
        if (f.Values.FirstOrDefault(x => v.Equals(Value(f, Definition.Plain(x.Value)))) is { } choice) return arabic && choice.LabelAr != "" ? choice.LabelAr : choice.Label;
        return f.Type switch
        {
            "reference" => label,
            "boolean" => (bool)v ? arabic ? "نعم" : "Yes" : arabic ? "لا" : "No",
            "date" => DateTime.ParseExact(v.ToString()!, "yyyy-MM-dd", System.Globalization.CultureInfo.InvariantCulture),
            "datetime" => TimeZoneInfo.ConvertTimeFromUtc(Definition.Moment(v), TimeZoneInfo.FindSystemTimeZoneById(Definition.All.Timezone)),
            _ => v.ToString(),
        };
    }

    private sealed class Undo : Exception;

    /// <summary>All rows or none. A reference is given by its id or by its title.</summary>
    public object Import(string entity, string csv, bool trial)
    {
        var e = Definition.Of(entity);
        _access.Require(e.Access["create"]);
        var rows = Csv.Read(csv);
        var names = rows.FirstOrDefault() ?? [];
        if (rows.Count is < 2 or > 5001 || !names.All(e.Fields.ContainsKey) || names.Distinct().Count() != names.Count)
        {
            throw new ApiError(422, "import", "The first line must have the names of fields, and 1 to 5000 lines must follow.");
        }
        var errors = new List<object>();
        var done = rows.Count - 1;
        try
        {
            db.Transaction(() =>
            {
                for (var i = 1; i < rows.Count && errors.Count < 100; i++)
                {
                    var cells = rows[i];
                    if (cells.Count != names.Count)
                    {
                        errors.Add(new { line = i + 1, message = "The number of cells differs from the first line.", fields = new { } });
                        continue;
                    }
                    try
                    {
                        db.Transaction(() => Insert(entity, names.Zip(cells).ToDictionary(x => x.First, x => JsonSerializer.SerializeToElement(
                            e.Fields[x.First].Type == "reference" && x.Second != "" && !Whole().IsMatch(x.Second) ? ByTitle(e.Fields[x.First].To, x.Second) : (object)x.Second))));
                    }
                    catch (ApiError x)
                    {
                        errors.Add(new { line = i + 1, message = x.Message, fields = x.Fields });
                    }
                }
                return trial || errors.Count > 0 ? throw new Undo() : 0;
            });
        }
        catch (Undo)
        {
            done = 0;
        }
        return new { imported = done, lines = rows.Count - 1, errors };
    }

    private long ByTitle(string entity, string title)
    {
        var found = db.Rows(new Sql("SELECT id").Add(Visible(entity, "read")).Add($" AND {Definition.Of(entity).Title[0]} = ? ORDER BY id{db.Page(2)}", title));
        return found.Count == 1 ? (long)found[0]["id"]! : 0;
    }

    // --- attached files ----------------------------------------------------------------------------------------------------
    public List<object> Files(string entity, long id)
    {
        Find(entity, id);
        MayFiles(entity);
        return db.Rows("SELECT * FROM sys_files WHERE entity = ? AND record_id = ? ORDER BY name, version DESC", entity, id).Select(f => (object)new
        {
            id = f["id"], name = f["name"], version = f["version"], bytes = f["bytes"], sha256 = f["sha256"], username = f["username"], at = Definition.Iso(f["at"]),
        }).ToList();
    }

    /// <summary>The files of a record can be for fewer people than the record itself.</summary>
    private void MayFiles(string entity)
    {
        if (Definition.Of(entity).AttachmentRoles is { } roles) _access.Require(roles);
    }

    /// <summary>A file with the same name becomes the next version; the earlier ones stay.</summary>
    public List<object> Attach(string entity, long id, string name, byte[] content) => Guarded(() =>
    {
        Find(entity, id, "update", true);
        if (!Definition.Of(entity).Attachments) throw ApiError.NotFound();
        MayFiles(entity);
        Attachments.Check(name, content);
        var hash = Attachments.Keep(db.Settings, content);
        var version = 1 + (long)(db.Row("SELECT max(version) AS v FROM sys_files WHERE entity = ? AND record_id = ? AND name = ?", entity, id, name)!["v"] ?? 0L);
        db.Run("INSERT INTO sys_files (entity, record_id, name, version, bytes, sha256, username, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", entity, id, name, version, (long)content.Length, hash,
            person.Username, Definition.Stored(Definition.Now()));
        Audited(entity, id, "attach", new() { ["file"] = new object?[] { null, $"{name} ({version})" } });
        return Files(entity, id);
    });

    public (string Name, byte[] Content) FileOf(string entity, long id, long file)
    {
        Find(entity, id);
        MayFiles(entity);
        var f = db.Row("SELECT * FROM sys_files WHERE id = ? AND entity = ? AND record_id = ?", file, entity, id) ?? throw ApiError.NotFound();
        return ((string)f["name"]!, Attachments.Read(db.Settings, (string)f["sha256"]!));
    }
}
