using System.Data.Common;
using System.Text.Json;
using System.Text.RegularExpressions;
using Application.Custom;
using Application.Rules;
using Row = System.Collections.Generic.Dictionary<string, object?>;

namespace Application.Core;

/// <summary>What a person asks for: filter, search text and order.</summary>
public sealed record Ask(List<JsonElement> Filter, string Text, string Sort, string Direction, int Page, int Size);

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
    private Sql Visible(string entity, string operation)
    {
        _access.Require(Definition.Of(entity).Access[operation]);
        return new Sql($" FROM {entity} WHERE ").Add(_access.Limit(entity, operation));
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
                all.Add(" AND ").Add(Access.Contains(name, Definition.Plain(value)?.ToString() ?? ""));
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

    private Sql Asked(string entity, Ask ask)
    {
        var e = Definition.Of(entity);
        var q = Visible(entity, "read").Add(Filter(entity, ask.Filter));
        var text = ask.Text.Trim();
        if (text == "") return q;
        q.Add(" AND (1 = 0");
        foreach (var (n, f) in e.Fields) if (f.Type == "text" && _access.Readable(f)) q.Add(" OR ").Add(Access.Contains(n, text));
        if (e.Number != "") q.Add(" OR ").Add(Access.Contains("sys_number", text));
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
        var rows = db.Rows(new Sql("SELECT *").Add(from).Add(Order(entity, ask)).Add(db.Page(size, (long)(page - 1) * size)));
        return new { items = Shown(entity, rows), total = db.Count(from), page, size };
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
        foreach (var r in db.Rows(new Sql($"SELECT * FROM {entity} WHERE ").Add(Access.In("id", fresh)))) known[(long)r["id"]!] = Named(entity, r);
    }

    private string Named(string entity, Row r)
    {
        var e = Definition.Of(entity);
        var parts = e.Title.Where(n => _access.Readable(e.Fields[n])).Select(n => Value(e.Fields[n], r[n])).Prepend(r.GetValueOrDefault("sys_number")).Where(v => v is not null).ToList();
        return parts.Count == 0 ? $"#{r["id"]}" : string.Join(" ", parts);
    }

    public Row Get(string entity, long id)
    {
        var r = Find(entity, id);
        var e = Definition.Of(entity);
        var open = !Locked(entity, r);
        var flow = FlowOf(r);
        var item = Shown(entity, [r])[0];
        bool Can(string op) => open && person.Has(e.Access[op]) && May(entity, id, op);
        item["can"] = new { update = Can("update"), delete = Can("delete"), actions = Actions(entity, r), reverse = Reversible(entity, r) };
        item["pending"] = flow?.Pending;
        item["history"] = flow?.History ?? [];
        return item;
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
        return Definition.Of(entity).Workflow!.Transitions.Where(t => t.Value.From.Contains(flow.State) && person.Has(t.Value.Roles)).Select(t => t.Key).ToList();
    }

    // --- choices, reports and work -----------------------------------------------------------------------------------------
    /// <summary>The choices of a reference field. Fields it depends on must have a value first.</summary>
    public List<object> Options(string entity, string field, Dictionary<string, JsonElement> parents, string text)
    {
        var e = Definition.Of(entity);
        if (!e.Fields.TryGetValue(field, out var f) || f.Type != "reference" || !_access.Readable(f)) throw ApiError.NotFound();
        _access.Require([.. e.Access["read"], .. e.Access["create"], .. e.Access["update"]]);
        var to = Definition.Of(f.To);
        var q = new Sql("SELECT *").Add(Visible(f.To, "read"));
        foreach (var (parent, target) in f.FilterBy)
        {
            var id = parents.TryGetValue(parent, out var p) ? Definition.Plain(p)?.ToString() ?? "" : "";
            if (!Whole().IsMatch(id)) return [];
            q.Add($" AND {target} = ?", long.Parse(id));
        }
        foreach (var c in f.Choices) q.Add(" AND ").Add(_access.Where(c));
        string? Typed(string name)
        {
            try
            {
                return parents.TryGetValue(name, out var v) && e.Fields.TryGetValue(name, out var known) ? Stored(known, Given(known, v))?.ToString() : null;
            }
            catch (FormatException)
            {
                return null;
            }
        }
        q.Add(new Bookings(db).Free(entity, field, Typed, parents.TryGetValue("id", out var self) && self.TryGetInt64(out var id_) ? id_ : null));
        if (text.Trim() != "")
        {
            q.Add(" AND (1 = 0");
            foreach (var n in to.Title) if (to.Fields[n].Type == "text" && _access.Readable(to.Fields[n])) q.Add(" OR ").Add(Access.Contains(n, text.Trim()));
            q.Add(")");
        }
        return db.Rows(q.Add($" ORDER BY {(f.Sort == "" ? to.Title[0] : f.Sort)}{(f.Descending ? " DESC" : "")}, id{db.Page(100)}")).Select(r => (object)new { id = r["id"], label = Named(f.To, r) }).ToList();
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

    public object Report(string key)
    {
        var r = Definition.All.Reports.GetValueOrDefault(key) ?? throw ApiError.NotFound();
        _access.Require(r.Roles);
        var e = Definition.Of(r.Entity);
        if (new[] { r.GroupBy, r.Field }.Any(n => n is not ("" or "sys_state") && !_access.Readable(e.Fields[n]))) throw ApiError.Forbidden("You may not see a field of this report.");
        var from = Visible(r.Entity, "read");
        foreach (var c in r.Where) from.Add(" AND ").Add(_access.Where(c));
        var what = r.Measure switch { "average" => "avg", "minimum" => "min", "maximum" => "max", var m => m };
        what = (what == "avg" ? db.Average(r.Field) : $"{what}({(r.Field == "" ? "*" : r.Field)})") + " AS amount";
        if (r.GroupBy == "") return new { key, rows = new[] { new { group = (object?)null, label = "", value = Amount(db.Rows(new Sql($"SELECT {what}").Add(from))[0]["amount"]) } } };
        var rows = db.Rows(new Sql($"SELECT {r.GroupBy} AS part, {what}").Add(from).Add($" GROUP BY {r.GroupBy} ORDER BY {r.GroupBy}{db.Page(500)}"));
        var f = e.Fields.GetValueOrDefault(r.GroupBy);
        if (f?.Type == "reference") Title(f.To, rows.Select(x => x["part"]));
        return new
        {
            key,
            rows = rows.Select(x =>
            {
                var part = f is null ? x["part"] : Value(f, x["part"]);
                return new { group = part, label = part is null ? "" : f?.Type == "reference" ? _titles[f.To].GetValueOrDefault((long)part, "") : part.ToString(), value = Amount(x["amount"]) };
            }).ToList(),
        };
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
                if (p.By != person.Username) tasks.Add(new { entity = name, id = r["id"], title = Named(name, r), action = p.Action, by = p.By, since = p.At });
            }
        }
        return tasks;
    }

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
        if (e.Number != "") row["sys_number"] = Number(e.Number);
        if (RuleBook.Workflow(entity) is { } workflow) Place(row, workflow.Start(person.Username, now), workflow);
        var id = db.Insert(entity, ForDatabase(entity, row));
        Done(entity, id, "create", [], row);
        return (id, warnings);
    }

    private void Stamp(Row row, long? org, string now)
    {
        row["sys_version"] = 1L;
        row["sys_owner"] = person.Id;
        row["sys_org"] = org;
        row["sys_created_at"] = row["sys_updated_at"] = Definition.Stored(now);
        row["sys_updated_by"] = person.Username;
    }

    public Row Update(string entity, long id, long version, Dictionary<string, JsonElement> input) => Guarded(() =>
    {
        var before = Values(entity, Open(entity, id, version, "update"));
        var (row, warnings) = Checked(entity, before, input, id, "update");
        Store(entity, id, row, version);
        Done(entity, id, "update", before, row);
        return After(entity, id, warnings);
    });

    public void Delete(string entity, long id, long version) => Guarded(() =>
    {
        var before = Values(entity, Open(entity, id, version, "delete"));
        Judge(entity, before, "delete");
        foreach (var c in Definition.Of(entity).Children)
        {
            foreach (var child in db.Rows($"SELECT id FROM {c.Entity} WHERE {c.Field} = ?", id)) Audited(c.Entity, (long)child["id"]!, "delete", new() { ["with"] = new object?[] { null, $"{entity} {id}" } });
        }
        db.Run($"DELETE FROM {entity} WHERE id = ?", id);
        Done(entity, id, "delete", before, []);
        return 0;
    });

    private static ApiError Conflict() => new(409, "conflict", "Somebody else has changed this record. Open it again.");

    private static ApiError Closed() => new(409, "locked", "This record is closed for changes.");

    private Row Open(string entity, long id, long version, string operation)
    {
        var r = Find(entity, id, operation, true);
        if ((long)r["sys_version"]! != version) throw Conflict();
        foreach (var (n, f) in Definition.Of(entity).Fields) if (f.Cascade && r[n] is long above && Locked(f.To, Plainly(f.To, above, true)!)) throw Closed();
        return Locked(entity, r) ? throw Closed() : r;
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
    private (Row Row, List<Reason> Warnings) Checked(string entity, Row before, Dictionary<string, JsonElement> input, long? id, string trigger)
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
            else if (!_access.Writable(f))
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
        row = new Row(Hooks.BeforeSave(entity, Worked(entity, row), person));
        var changed = e.Fields.Keys.Any(n => !Equals(row[n], before[n]));
        foreach (var (n, f) in e.Fields)
        {
            var code = Wrong(f, row[n]);
            if (code == "" && f.Type == "reference" && row[n] is not null && (id is null || changed)) code = Choice(f, row, n, id is not null && Equals(row[n], before[n]));
            if (code != "") errors[n] = code;
        }
        foreach (var group in errors.Count > 0 ? [] : e.Unique.Concat(e.Fields.Where(f => f.Value.Unique).Select(f => new List<string> { f.Key })))
        {
            if (group.Any(n => row[n] is null)) continue;
            var q = new Sql($"FROM {entity} WHERE id <> ?", id ?? 0);
            foreach (var n in group) q.Add($" AND {n} = ?", Stored(e.Fields[n], row[n]));
            if (db.Count(q) > 0) errors[group[^1]] = "duplicate";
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
        if (!same) foreach (var c in f.Choices) q.Add(" AND ").Add(_access.Where(c)); // a choice of earlier stays valid until it is changed
        var target = db.Rows(q.Add(" AND id = ?", row[name])).FirstOrDefault();
        return target is null ? "not_found" : f.FilterBy.Any(x => !Equals(target[x.Value], row[x.Key])) ? "dependent" : "";
    }

    private static Row Worked(string entity, Row given)
    {
        var row = new Row(given);
        var fields = Definition.Of(entity).Fields.Where(f => f.Value.Compute is not null).ToList();
        foreach (var _ in fields)  // a value can be worked out from another one
        {
            foreach (var (n, f) in fields)
            {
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
            var to = e.Fields[link].To;
            if (!found.ContainsKey(link)) found[link] = row[link] is long id ? Plainly(to, id) : null;
            facts[name] = found[link] is { } r ? Value(Definition.Of(to).Fields[field], r[field]) : null;
        }
        return facts;
    }

    private string Number(string series)
    {
        var name = $"{series}-{Definition.Today()[..4]}";
        db.InsertNew("sys_numbers", new() { ["series"] = name, ["last_number"] = 0L }, "series");
        db.Run("UPDATE sys_numbers SET last_number = last_number + 1 WHERE series = ?", name);
        return $"{name}-{db.Row("SELECT last_number FROM sys_numbers WHERE series = ?", name)!["last_number"]:00000}";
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

    public Row Act(string entity, long id, string action, long version, string comment, string to) => Guarded(() =>
    {
        var r = Find(entity, id, "read", true);
        var workflow = RuleBook.Workflow(entity) ?? throw ApiError.NotFound();
        if ((long)r["sys_version"]! != version) throw Conflict();
        if (r["sys_reverses"] is not null) throw Closed();
        if (action == "delegate" && db.Row("SELECT id FROM sys_users WHERE username = ? AND active = ?", to, true) is null)
        {
            throw new ApiError(422, "validation", "This person does not exist.", new() { ["to"] = "not_found" });
        }
        var e = Definition.Of(entity);
        var values = Values(entity, r);
        var now = Definition.Now();
        var flow = FlowOf(r) ?? workflow.Start(person.Username, now);
        var said = workflow.Find(action) is { } step ? Judge(entity, values, action, step.Steps.Length > 0) : null;
        WorkflowRecord next;
        try
        {
            next = workflow.Act(flow, action, person.Username, person.Roles, Facts(entity, values), comment, now, to);
        }
        catch (Refused x)
        {
            throw new ApiError(x.Code is "not_permitted" or "same_person" ? 403 : 409, x.Code, Said[x.Code]);
        }
        var set = (said?.Values ?? []).ToDictionary(x => x.Key, x => Value(e.Fields[x.Key], x.Value));
        var before = new Row(values) { ["sys_state"] = flow.State };
        var after = new Row(values) { ["sys_state"] = next.State };
        foreach (var (n, v) in set) after[n] = v;
        Place(set, next, workflow);
        Store(entity, id, set, version);
        Done(entity, id, action, before, after, comment);
        return After(entity, id, Warnings(said));
    });

    private bool Reversible(string entity, Row r) =>
        Definition.Of(entity).Reversal is { } v && r["sys_state"] is string s && v.States.Contains(s) && r["sys_reverses"] is null && person.Has(v.Roles)
        && db.Row($"SELECT id FROM {entity} WHERE sys_reverses = ?", r["id"]) is null;

    /// <summary>Corrects a posted record by a second one with the opposite amounts. The posted record itself never changes.</summary>
    public Row Reverse(string entity, long id, string comment) => Guarded(() =>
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
        if (e.Number != "") made["sys_number"] = Number(e.Number);
        var other = db.Insert(entity, ForDatabase(entity, made));
        Done(entity, other, "reverse", [], made, comment);
        Audited(entity, id, "reversed", new() { ["by"] = new object?[] { null, other } });
        return After(entity, other);
    });

    /// <summary>What happens when nobody acts in time: escalations, time limits, old sessions. Runs regularly.</summary>
    public static int Tick(Database db)
    {
        var count = 0;
        foreach (var (name, e) in Definition.All.Entities)
        {
            if (e.Workflow is null) continue;
            var workflow = RuleBook.Workflow(name)!;
            foreach (var one in db.Rows($"SELECT id FROM {name} WHERE sys_flow IS NOT NULL ORDER BY id"))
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
        if (action is not ("delete" or "total")) new Bookings(db).Check(entity, id, (n, i) => Plainly(n, i) is { } r ? Named(n, r) : $"#{i}", (n, i) => May(n, i, "read"));
        Audited(entity, id, action, changes);
        foreach (var t in e.Totals)
        {
            foreach (var above in new[] { before.GetValueOrDefault(t.Link), after.GetValueOrDefault(t.Link) }.OfType<long>().Distinct()) Sum(t.Entity, above);
        }
        foreach (var note in Definition.All.Notifications) if (note.Event == $"{entity}.{action}") Notify(note, entity, id);
        Hooks.AfterSave(entity, id, action, person);
    }

    private void Sum(string entity, long id)
    {
        var r = Plainly(entity, id, true);
        if (r is null) return;
        var e = Definition.Of(entity);
        var before = Values(entity, r);
        var after = new Row(before);
        foreach (var (n, f) in e.Fields)
        {
            if (f.Rollup is not { } x) continue;
            var lines = db.Rows($"SELECT {(x.Fn == "sum" ? x.Field : "id")} AS v FROM {x.Entity} WHERE {x.Link} = ?", id);
            var sum = x.Fn == "count" ? lines.Count.ToString()
                : lines.Select(l => RuleRuntime.Canonical("number", l["v"]) ?? "0").Aggregate("0", (a, b) => Amounts.Calculate("add", a, b));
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

    /// <summary>Everybody who has one of the roles and may see the record gets the message.</summary>
    private void Notify(Note note, string entity, long id)
    {
        foreach (var u in db.Rows("SELECT id FROM sys_users WHERE active = ?", true))
        {
            var other = Person.Load(db, (long)u["id"]!);
            if (other is null || other.Id == person.Id || !other.Has(note.Roles) || !new Records(db, other).May(entity, id, "read")) continue;
            db.Run("INSERT INTO sys_notes (member, at, entity, record_id, message, message_ar, seen) VALUES (?, ?, ?, ?, ?, ?, ?)", other.Id, Definition.Stored(Definition.Now()), entity, id,
                note.Text, note.TextAr, false);
        }
    }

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
        foreach (var part in db.Rows(new Sql("SELECT *").Add(Asked(entity, ask)).Add(Order(entity, ask)).Add(db.Page(50000))).Chunk(500))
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
        return db.Rows("SELECT * FROM sys_files WHERE entity = ? AND record_id = ? ORDER BY name, version DESC", entity, id).Select(f => (object)new
        {
            id = f["id"], name = f["name"], version = f["version"], bytes = f["bytes"], sha256 = f["sha256"], username = f["username"], at = Definition.Iso(f["at"]),
        }).ToList();
    }

    /// <summary>A file with the same name becomes the next version; the earlier ones stay.</summary>
    public List<object> Attach(string entity, long id, string name, byte[] content) => Guarded(() =>
    {
        Find(entity, id, "update", true);
        if (!Definition.Of(entity).Attachments) throw ApiError.NotFound();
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
        var f = db.Row("SELECT * FROM sys_files WHERE id = ? AND entity = ? AND record_id = ?", file, entity, id) ?? throw ApiError.NotFound();
        return ((string)f["name"]!, Attachments.Read(db.Settings, (string)f["sha256"]!));
    }
}
