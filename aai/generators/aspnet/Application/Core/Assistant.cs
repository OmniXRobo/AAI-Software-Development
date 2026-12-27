using System.Globalization;
using System.Text.Json;
using System.Text.RegularExpressions;
using Row = System.Collections.Generic.Dictionary<string, object?>;

namespace Application.Core;

/// <summary>What a conversation knows so far. The page keeps it and sends it back; nothing in it is trusted, every value is looked up again.</summary>
public sealed class Draft
{
    public Dictionary<string, string> Values { get; set; } = [];
    /// <summary>How a value came about when the person did not say it: only, assumed or offered.</summary>
    public Dictionary<string, string> Notes { get; set; } = [];
    public Dictionary<string, List<long>> Among { get; set; } = [];
    public string Day { get; set; } = "";
    public string EndDay { get; set; } = "";
    public int? Start { get; set; }
    public int? End { get; set; }
    public int? Minutes { get; set; }
    public List<DraftLine> Lines { get; set; } = [];
    public string Asked { get; set; } = "";

    public bool Empty => Values.Count == 0 && Day == "" && Start is null && End is null && Minutes is null && Lines.Count == 0 && Among.Count == 0;
}

public sealed class DraftLine
{
    public int Kind { get; set; }
    public long Id { get; set; }
    public int? Minutes { get; set; }
    public string Place { get; set; } = "";
}

/// <summary>A value that a person can choose with one click.</summary>
public sealed record Pick(string Label, string Field, string Value);
public sealed record Shown(string Entity, object Item, Dictionary<string, string> Notes, List<string> Fields);
public sealed record Because(string Title, object Error);
public sealed record Leads(string Entity, long? Id, string Label, List<object>? Filter = null);

/// <summary>One answer of the assistant.</summary>
public sealed class Reply
{
    public string Say { get; set; } = "";
    public string Result { get; set; } = "ANSWERED";
    public Draft? Draft { get; set; }
    public List<Pick> Picks { get; set; } = [];
    public List<Shown> Summary { get; set; } = [];
    public long? Proposal { get; set; }
    public Shown? Record { get; set; }
    public List<Because> Reasons { get; set; } = [];
    public List<Leads> Links { get; set; } = [];
    /// <summary>Parts of the manual that answer the question.</summary>
    public List<Part> Manual { get; set; } = [];
    public string Model { get; set; } = "";
    public bool ModelMissing { get; set; }
    /// <summary>The values found so far, for the normal form.</summary>
    public Dictionary<string, object?>? Form { get; set; }
    public Dictionary<string, string>? FormNames { get; set; }
}

/// <summary>Prepares a record from sentences, says why something is not possible, and answers questions about live data. It uses the rights of the person, tries everything
/// without writing, and writes only what the person has confirmed. It never decides: approving, signing in and codes stay with people.</summary>
public sealed partial class Assistant(Database db, Person asking, Speech speech)
{
    private const int Shows = 12;
    private const string Rules = "rules";
    private static readonly string[] Decides = ["approve", "authorize", "authorise", "reject", "refuse", "archive", "cancel", "submit", "release", "اعتمد", "وافق", "ارفض", "الغ", "صادق"];
    private static readonly string[] Why = ["why", "reason", "reasons", "لماذا", "سبب"];
    private static readonly string[] How = ["how", "كيف"];
    private static readonly string[] Again = ["start again", "start over", "forget it", "reset", "ابدا من جديد", "من جديد"];
    private static readonly string[] Ends = ["until", "till", "by", "arrive", "arriving", "arrives", "arrival", "end", "ends", "back", "حتي", "وصول", "تصل", "يصل", "نصل"];

    [GeneratedRegex(@"\A[a-z]{2,8}-\d{4}(-\d+)+\z")]
    private static partial Regex NumberLike();

    private readonly Person person = asking with { Assistant = true };
    private readonly Records _records = new(db, asking with { Assistant = true });
    private readonly Dictionary<string, List<(long Id, List<Words> Names, Row Row)>> _known = [];
    private static Assisting Own => Definition.All.Assistant ?? throw ApiError.NotFound();
    private static Preparing Plan => Own.Prepare;
    private static Entity Target => Definition.Of(Plan.Entity);
    private static readonly List<string> Times = Definition.All.Assistant?.Prepare is { } p ? p.Fields.Where(f => Definition.Of(p.Entity).Fields[f.Field].Type == "datetime").Select(f => f.Field).ToList() : [];
    private string _model = Rules;
    private bool _missing;
    private string _request = "";

    public static bool May(Person person, string what) => Definition.All.Assistant is { } a && (what == "see" ? person.Admin || person.Has(a.See) : person.Has(a.Roles));

    private string T(string english, string arabic) => person.Arabic ? arabic : english;

    private string Label(Field f) => person.Arabic ? f.LabelAr : f.Label;

    private static Asking Ask(string field) => Plan.Fields.First(f => f.Field == field);

    // --- the conversation --------------------------------------------------------------------------------------------------
    public Reply Say(string text, Draft? given, string field, string value)
    {
        if (!May(person, "use")) throw ApiError.Forbidden();
        if (text.Length > 1000) throw ApiError.Invalid(new() { ["text"] = "too_long" });
        var draft = Trusted(given ?? new Draft());
        var (clean, codes) = Words.WithoutCodes(text);
        _request = clean;
        if (codes)
        {
            return Told("codes", "REFUSED", T("I did not use this and did not keep it. Codes, passwords and telephone numbers do not belong here. Enter your code only in the dialog of the step itself.",
                "لم أستخدم هذا ولم أحفظه. لا تكتب الرموز أو كلمات المرور أو أرقام الهاتف هنا. أدخل رمزك فقط في نافذة الخطوة نفسها."), draft);
        }
        if (field != "")
        {
            _request = Chosen(field, value);
            Choose(draft, field, value);
            return Next(draft, []);
        }
        var words = new Words(clean);
        if (words.All.Count == 0) return Help(draft);
        if (Again.Any(a => words.Has(a)) && words.All.Count < 6) return Told("prepare", "ANSWERED", T("I have forgotten the draft. What shall I prepare?", "تم مسح المسودة. ماذا أُحضّر؟"), new Draft());
        var record = Numbered(words);
        if (record is null && Manual.On && How.Any(h => words.Has(h)) && !words.Has("how many")) return FromManual(clean, draft);
        if (words.All.Any(w => Decides.Any(d => w.Plain == Words.Simple(d))) && (record is not null || Decides.Any(d => words.All[0].Plain == Words.Simple(d))) || (words.Has("sign in") && !words.Has("how many")))
        {
            return Refused(record);
        }
        if (Why.Any(w => words.Has(w))) return Explain(words, draft);
        if (record is { } one) return Tell(one.Entity, one.Id);
        if (words.All.Find(w => NumberLike().IsMatch(w.Plain)) is { } unknown) return Told("tell", "ANSWERED", T($"I have no data about {unknown.Raw}. It does not exist, or you may not see it.", $"لا توجد لدي بيانات عن {unknown.Raw}. غير موجود أو لا يمكنك رؤيته."), draft);
        var asks = words.Has("how many") || words.Has("كم") || words.Has("عدد") || new[] { "which", "show", "list", "what", "اعرض", "ما", "اي" }.Contains(words.All[0].Plain);
        if (asks && draft.Asked == "" && Question(words) is { } answer) return answer;
        return Prepare(words, draft, clean);
    }

    private Reply FromManual(string question, Draft draft)
    {
        var parts = Manual.Find(question, person);
        var reply = Told("manual", "ANSWERED", parts.Count > 0 ? T("The manual says:", "يقول الدليل:") : T("The manual has no answer to this. Please ask your administrator.", "لا توجد إجابة عن هذا في الدليل. يرجى سؤال المسؤول."), draft);
        reply.Manual = parts;
        return reply;
    }

    /// <summary>What a click on a choice says, for the list of actions.</summary>
    private string Chosen(string field, string value)
    {
        var spec = Target.Fields.GetValueOrDefault(field);
        if (field.StartsWith("line.", StringComparison.Ordinal) && int.TryParse(field[5..], out var kind) && kind >= 0 && kind < Plan.Lines.Count) spec = Definition.Of(Plan.Lines[kind].Entity).Fields[Plan.Lines[kind].Field];
        var said = spec is { Type: "reference" } && long.TryParse(value, out var id) && person.Has(Definition.Of(spec.To).Access["read"]) ? $"{spec.Label}: {Title(spec.To, id)}" : $"{field}: {value}";
        return said.Length > 500 ? said[..500] : said;
    }

    /// <summary>Only what has the right form; whether a value exists and may be used is asked again each time.</summary>
    private static Draft Trusted(Draft d)
    {
        d.Values = d.Values.Where(v => Target.Fields.TryGetValue(v.Key, out var f) && f.Type is "reference" or "integer" && long.TryParse(v.Value, NumberStyles.None, CultureInfo.InvariantCulture, out _)).ToDictionary();
        d.Among = d.Among.Where(a => Target.Fields.ContainsKey(a.Key)).ToDictionary();
        d.Lines = d.Lines.Where(l => l.Kind >= 0 && l.Kind < Plan.Lines.Count).Take(10).ToList();
        if (!DateOnly.TryParseExact(d.Day, "yyyy-MM-dd", out _)) d.Day = "";
        if (!DateOnly.TryParseExact(d.EndDay, "yyyy-MM-dd", out _)) d.EndDay = "";
        if (d.Start is < 0 or > 1439) d.Start = null;
        if (d.End is < 0 or > 1439) d.End = null;
        if (d.Minutes is < 1 or > 100000) d.Minutes = null;
        foreach (var l in d.Lines)
        {
            if (l.Minutes is < 1 or > 1440) l.Minutes = null;
            if (l.Place.Length > 160) l.Place = l.Place[..160];
        }
        return d;
    }

    private Reply Prepare(Words words, Draft draft, string text)
    {
        if (!person.Has(Target.Access["create"]))
        {
            return Told("prepare", "ANSWERED", T($"You have no permission to create {Target.Plural.ToLowerInvariant()}. I can answer questions about the data that you may see.", $"ليست لديك صلاحية لإنشاء {Target.PluralAr}. يمكنني الإجابة عن أسئلة حول البيانات المتاحة لك."), draft);
        }
        var named = Labels(Plan.Entity).Where(words.Take).Any();
        var pending = draft.Asked;
        var found = Fill(ref words, draft, text);
        foreach (var l in Plan.Fields.Where(f => f.Offer).Select(f => Target.Fields[f.Field].To).Concat(Plan.Lines.Where(l => l.Offer).Select(l => Definition.Of(l.Entity).Fields[l.Field].To)).SelectMany(Labels)) words.Take(l);
        var left = words.NotUnderstood();
        if (speech.On && (left.Count > 0 || !found) && pending is not "place" && WithModel(text, draft)) (found, left) = (true, []);
        if (!found && draft.Empty && !named) return Help(draft);
        var say = new List<string>();
        if (left.Count > 0) say.Add(T($"I did not understand: {string.Join(", ", left.Take(6))}.", $"لم أفهم: {string.Join("، ", left.Take(6))}."));
        return Next(draft, say);
    }

    private Reply Help(Draft draft) => Told("help", _missing ? "UNAVAILABLE" : "ANSWERED", T(
        $"I can prepare a {Target.Label.ToLowerInvariant()} from a sentence, say why a choice is not possible, and answer questions such as \"how many {Target.Plural.ToLowerInvariant()} are there today\". I never approve or sign in for anybody.",
        $"يمكنني تحضير {Target.LabelAr} من جملة، وتوضيح سبب عدم إمكانية اختيار ما، والإجابة عن أسئلة مثل «كم عدد {Target.PluralAr} اليوم». لا أوافق ولا أسجل الحضور نيابة عن أحد."), draft);

    private Reply Told(string action, string result, string say, Draft? draft = null, string entity = "", long? id = null)
    {
        Log(action, result, entity, id, "", null);
        return Finished(new Reply { Say = say, Result = result, Draft = draft });
    }

    /// <summary>When the model was needed and did not answer, the person gets the normal form with what was found so far.</summary>
    private Reply Finished(Reply r)
    {
        r.Model = _model;
        r.ModelMissing = _missing;
        if (r.Draft is { Empty: false } d && person.Has(Target.Access["create"]))
        {
            var values = Input(d);
            r.Form = values.ToDictionary(v => v.Key, v => Definition.Plain(v.Value) is { } x && Target.Fields[v.Key].Type is "reference" or "integer" ? (object)long.Parse(x.ToString()!) : Definition.Plain(v.Value));
            r.FormNames = values.Where(v => Target.Fields[v.Key].Type == "reference").ToDictionary(v => v.Key, v => Title(Target.Fields[v.Key].To, long.Parse(d.Values[v.Key])));
        }
        return r;
    }

    private long Log(string action, string result, string entity, long? id, string title, string? proposal) => db.Insert("sys_assistant", new()
    {
        ["at"] = Definition.Stored(Definition.Now()), ["username"] = person.Username, ["model"] = _model.Length > 80 ? _model[..80] : _model, ["request"] = _request, ["action"] = action, ["result"] = result,
        ["entity"] = entity, ["record_id"] = id, ["title"] = title.Length > 200 ? title[..200] : title, ["proposal"] = proposal,
    });

    // --- understanding -----------------------------------------------------------------------------------------------------
    private static List<string> Labels(string entity)
    {
        var e = Definition.Of(entity);
        return new[] { e.Plural, e.PluralAr, e.Label, e.LabelAr }.Concat(Own.Words.GetValueOrDefault(entity) ?? []).Where(x => x != "").Distinct().OrderByDescending(x => x.Length).ToList();
    }

    private (string Entity, long Id)? Numbered(Words words)
    {
        foreach (var w in words.All.Where(w => w.Raw.Contains('-') && w.Raw.Length is > 5 and < 40 && char.IsDigit(w.Plain[^1]) && char.IsLetter(w.Plain[0])))
        {
            if (_records.Numbered(w.Raw.ToUpperInvariant()) is not { } found) continue;
            w.Used = true;
            return found;
        }
        return null;
    }

    /// <summary>The fields on which the choices of this one depend, the nearest first.</summary>
    private static List<string> Above(Entity e, string field)
    {
        var all = new List<string>();
        for (var next = new List<string> { field }; next.Count > 0;)
        {
            next = next.SelectMany(n => e.Fields[n].FilterBy.Keys).Where(n => !all.Contains(n)).Distinct().ToList();
            all.AddRange(next);
        }
        return all;
    }

    private List<(long Id, List<Words> Names, Row Row)> Known(string entity, Words sentence)
    {
        if (!person.Has(Definition.Of(entity).Access["read"])) return [];
        if (_known.TryGetValue(entity, out var known)) return known;
        var names = _records.Names(entity);
        if (names.Count == 0) return [];
        var few = _records.HowMany(entity) <= 1000;
        var parts = new HashSet<string>();
        for (var i = 0; !few && i < sentence.All.Count; i++) for (var n = 1; n <= 4 && i + n <= sentence.All.Count; n++) parts.Add(string.Join(' ', sentence.All.Skip(i).Take(n).Select(w => w.Raw.ToLowerInvariant())));
        var rows = few ? _records.All(entity, [], 1000) : parts.Count == 0 ? [] : _records.Called(entity, names, [.. parts]);
        known = rows.Select(r => ((long)r["id"]!, names.Select(n => r[n] as string).Where(x => !string.IsNullOrWhiteSpace(x)).Distinct().Select(x => new Words(x!)).ToList(), r)).ToList();
        if (few) _known[entity] = known;
        return known;
    }

    private sealed record Hit(int At, int Length, string Entity, List<long> Ids);

    /// <summary>The names of records in the sentence, the longest first, so that a station wins over the city in its name.</summary>
    private List<Hit> Hits(Words words, IEnumerable<string> entities)
    {
        var all = new List<Hit>();
        foreach (var entity in entities.Distinct())
        {
            var found = new Dictionary<(int, int), HashSet<long>>();
            foreach (var (id, names, _) in Known(entity, words))
            {
                foreach (var name in names)
                {
                    for (var i = 0; i + name.All.Count <= words.All.Count && name.All.Count > 0; i++)
                    {
                        if (!Enumerable.Range(0, name.All.Count).All(k => !words.All[i + k].Used && Words.Same(words.All[i + k], name.All[k]))) continue;
                        if (!found.TryGetValue((i, name.All.Count), out var ids)) found[(i, name.All.Count)] = ids = [];
                        ids.Add(id);
                    }
                }
            }
            all.AddRange(found.Select(f => new Hit(f.Key.Item1, f.Key.Item2, entity, [.. f.Value])));
        }
        var kept = new List<Hit>();
        foreach (var h in all.OrderByDescending(h => h.Length).ThenBy(h => h.At))
        {
            if (!kept.Exists(k => h.At < k.At + k.Length && k.At < h.At + h.Length && !(k.At == h.At && k.Length == h.Length))) kept.Add(h);
        }
        foreach (var h in kept) words.Use(h.At, h.Length);
        return [.. kept.OrderBy(h => h.At)];
    }

    /// <summary>Puts everything that the sentence says into the draft. A new value replaces an old one, and what depended on the old one is asked again.</summary>
    private bool Fill(ref Words sentence, Draft draft, string text)
    {
        var fresh = new HashSet<string>();
        var asked = draft.Asked;
        if (asked == "place" && Waiting(draft) is { } open)
        {
            open.Place = text.Length > 160 ? text[..160] : text;
            draft.Asked = "";
            sentence.Use(0, sentence.All.Count);
            return true;
        }
        if (asked is "start" or "end" or "minutes" && sentence.All.Count > 0 && char.IsDigit(sentence.All[0].Plain[0])) sentence = new Words((asked == "minutes" ? "" : "at ") + text + (asked == "minutes" && sentence.All.Count == 1 ? " minutes" : ""));
        var (words, some) = (sentence, false);
        var length = Moments(draft) is var (was, over) ? (int)(over - was).TotalMinutes : 0;
        for (var span = words.Span(); span is { } s; span = words.Span())
        {
            words.Use(s.At, s.Length);
            some = true;
            if (asked == "minutes" && Waiting(draft) is { } line) line.Minutes = s.Minutes;
            else if (!Stop(words, draft, s.At, s.At + s.Length - 1, s.Minutes)) (draft.Minutes, draft.End, draft.EndDay) = (s.Minutes, null, "");
        }
        for (var i = 0; i < words.All.Count; i++) if (!words.All[i].Used && Stop(words, draft, i, i, null)) some = true;
        var today = DateOnly.ParseExact(Definition.Today(), "yyyy-MM-dd", CultureInfo.InvariantCulture);
        if (words.Day(today) is { } day)
        {
            draft.Day = day.Day.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture);
            draft.EndDay = "";
            Note(draft, "day", day.Sure ? "" : "assumed");
            some = true;
            if (words.Day(today) is { } last && last.Day >= day.Day) draft.EndDay = last.Day.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture);
        }
        foreach (var f in Plan.Fields.Where(f => f.Words.Count > 0))
        {
            if (words.Beside(f.Words) is not { } n) continue;
            draft.Values[f.Field] = n.ToString(CultureInfo.InvariantCulture);
            some = true;
        }
        var counted = Plan.Fields.Where(f => f.CountField != "").Select(f => (f, n: words.Beside(f.CountWords))).Where(x => x.n is not null).ToList();
        var chains = Plan.Fields.Where(f => Target.Fields[f.Field].Type == "reference").Select(f => (f.Field, Chain: (List<string>)[f.Field, .. Above(Target, f.Field)])).ToList();
        var offers = Plan.Lines.Select((l, i) => (l, i)).Where(x => x.l.Offer).ToList();
        var last_ = "";
        Hit? before = null;
        foreach (var spot in Hits(words, chains.SelectMany(c => c.Chain).Select(n => Target.Fields[n].To).Concat(offers.Select(o => Definition.Of(o.l.Entity).Fields[o.l.Field].To))).GroupBy(h => h.At))
        {
            var hits = spot.ToList();
            var fits = chains.Where(c => c.Chain.Exists(n => hits.Exists(h => h.Entity == Target.Fields[n].To))).ToList();
            var chosen = fits.Find(c => Ask(c.Field).After.Count > 0 && words.After(spot.Key, Ask(c.Field).After)).Field
                ?? (before is not null && fits.Exists(c => c.Field == last_) && Together(before, hits, words) ? last_ : null)
                ?? fits.Find(c => c.Chain.Contains(asked)).Field
                ?? fits.Find(c => !c.Chain.Exists(fresh.Contains) && !(Ask(c.Field).After.Count > 0 && draft.Values.ContainsKey(c.Field))).Field ?? fits.FirstOrDefault().Field;
            some = true;
            if (chosen is not null)
            {
                var name = fits.Find(c => c.Field == chosen).Chain.Find(n => hits.Exists(h => h.Entity == Target.Fields[n].To))!;
                var hit = hits.Find(h => h.Entity == Target.Fields[name].To)!;
                Put(draft, name, hit.Ids, fresh);
                (last_, before) = (chosen, hit);
                continue;
            }
            foreach (var (l, i) in offers)
            {
                if (hits.Find(h => h.Entity == Definition.Of(l.Entity).Fields[l.Field].To) is not { Ids.Count: 1 } hit) continue;
                if (draft.Lines.Find(x => x.Kind == i) is { } old) old.Id = hit.Ids[0];
                else draft.Lines.Add(new DraftLine { Kind = i, Id = hit.Ids[0] });
                draft.Notes.Remove($"line.{i}");
            }
        }
        foreach (var (f, n) in counted)
        {
            some = true;
            if (fresh.Contains(f.Field)) continue;
            Put(draft, f.Field, _records.All(Target.Fields[f.Field].To, Fixed(draft, f.Field), 500).Where(r => Equals(Convert.ToInt64(r[f.CountField] ?? 0L), n)).Select(r => (long)r["id"]!).ToList(), fresh);
        }
        // Less than the whole name is enough when only one choice has this word: business for Business trip.
        foreach (var (field, _) in chains.Where(c => !draft.Values.ContainsKey(c.Field) && (c.Field == asked || (c.Chain.Count == 1 && !Ask(c.Field).Offer))))
        {
            var part = Known(Target.Fields[field].To, words).Where(k => k.Names.Exists(n => n.All.Exists(x => x.Plain.Length > 3 && words.All.Exists(w => !w.Used && Words.Same(w, x))))).ToList();
            if (part.Count is 0 or > Shows) continue;
            foreach (var w in words.All.Where(w => part.Exists(k => k.Names.Exists(n => n.All.Exists(x => x.Plain.Length > 3 && Words.Same(w, x)))))) w.Used = true;
            Put(draft, field, part.Select(k => k.Id).ToList(), fresh);
            some = true;
        }
        foreach (var clock in words.Clocks())
        {
            some = true;
            if (asked == "end" || fresh.Contains("start") || (asked != "start" && words.After(clock.At, Ends, 3))) 
            {
                (draft.End, draft.Minutes) = (clock.Minutes, null);
                fresh.Add("end");
            }
            else
            {
                draft.Start = clock.Minutes;
                fresh.Add("start");
            }
            Note(draft, fresh.Contains("end") ? "end" : "start", clock.Sure ? "" : "assumed");
        }
        // Another start alone moves the end with it.
        if (length > 0 && fresh.Contains("start") && !fresh.Contains("end") && draft.Minutes is null) (draft.Minutes, draft.End, draft.EndDay) = (length, null, "");
        draft.Asked = "";
        return some;
    }

    private static Draft Copy(Draft d) => JsonSerializer.Deserialize<Draft>(JsonSerializer.Serialize(d, Definition.Json), Definition.Json)!;

    private static void Note(Draft d, string field, string note)
    {
        if (note == "") d.Notes.Remove(field);
        else d.Notes[field] = note;
    }

    /// <summary>Whether a name belongs to the one before it, as in Deira, Dubai.</summary>
    private bool Together(Hit before, List<Hit> now, Words words)
    {
        if (now[0].At > before.At + before.Length + 1) return false;
        bool Below(string child, long id, string parent, long of) => Known(child, words).Find(k => k.Id == id).Row is { } r && Definition.Of(child).Fields.Any(f => f.Value.To == parent && Equals(r[f.Key], of));
        return now.Exists(h => h.Entity != before.Entity && h.Ids.Exists(a => before.Ids.Exists(b => Below(h.Entity, a, before.Entity, b) || Below(before.Entity, b, h.Entity, a))));
    }

    /// <summary>A line with a time, such as a meal stop of 30 minutes, near this place of the sentence.</summary>
    private bool Stop(Words words, Draft draft, int from, int to, int? minutes)
    {
        for (var i = 0; i < Plan.Lines.Count; i++)
        {
            var l = Plan.Lines[i];
            if (l.From == "") continue;
            var own = l.Words.Select(w => new Words(w).All[0]).ToList();
            var near = Enumerable.Range(Math.Max(0, from - (minutes is null ? 0 : 4)), words.All.Count).TakeWhile(k => k < words.All.Count && k <= to + 4).Where(k => !words.All[k].Used).ToList();
            var at = near.Where(k => own.Exists(o => Words.Same(o, words.All[k]))).DefaultIfEmpty(-1).First();
            if (at < 0 || (minutes is null && at != from)) continue;
            words.All[at].Used = true;
            var line = new DraftLine { Kind = i, Minutes = minutes };
            foreach (var kind in Known(Definition.Of(l.Entity).Fields[l.Field].To, words))
            {
                var said = kind.Names.SelectMany(n => n.All).Where(n => !own.Exists(o => Words.Same(o, n))).ToList();
                var place = Enumerable.Range(Math.Max(0, at - 3), 7).Where(k => k < words.All.Count && !words.All[k].Used && said.Exists(n => Words.Same(n, words.All[k]))).DefaultIfEmpty(-1).First();
                if (place < 0) continue;
                words.All[place].Used = true;
                line.Id = kind.Id;
                break;
            }
            draft.Lines.Add(line);
            return true;
        }
        return false;
    }

    private void Put(Draft draft, string field, List<long> ids, HashSet<string> fresh)
    {
        foreach (var n in Target.Fields.Keys.Where(n => n != field && !fresh.Contains(n) && Above(Target, n).Contains(field)))
        {
            draft.Values.Remove(n);
            draft.Among.Remove(n);
            draft.Notes.Remove(n);
        }
        draft.Notes.Remove(field);
        draft.Among.Remove(field);
        if (ids.Count == 1) draft.Values[field] = ids[0].ToString(CultureInfo.InvariantCulture);
        else
        {
            draft.Values.Remove(field);
            if (ids.Count > 1) draft.Among[field] = ids;
        }
        fresh.Add(field);
    }

    private bool WithModel(string text, Draft draft)
    {
        _model = speech.Name;
        var fields = new Dictionary<string, string>();
        foreach (var f in Plan.Fields.Where(f => !f.Offer))
        {
            var spec = Target.Fields[f.Field];
            if (spec.Type == "datetime") fields[f.Field] = $"{spec.Label}, date and time as yyyy-MM-dd HH:mm";
            else if (spec.Type != "reference") fields[f.Field] = $"{spec.Label}, a number";
            else fields[f.Field] = $"{spec.Label}, one of: {string.Join("; ", Known(spec.To, new Words(text)).Take(60).Select(k => Title(spec.To, k.Id)))}";
        }
        if (speech.Sort(text, fields, Definition.Today()) is not { } said)
        {
            _missing = true;
            return false;
        }
        var some = false;
        foreach (var (field, value) in said.Where(s => fields.ContainsKey(s.Key) && s.Value.Length is > 0 and < 100))
        {
            if (Times.IndexOf(field) is >= 0 and var which)
            {
                if (!DateTime.TryParseExact(value, ["yyyy-MM-dd HH:mm", "yyyy-MM-ddTHH:mm", "yyyy-MM-dd"], CultureInfo.InvariantCulture, DateTimeStyles.None, out var at)) continue;
                if (which == 0 && draft.Day == "") (draft.Day, draft.Notes["day"]) = (at.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture), "assumed");
                if (value.Length > 10 && which == 0 && draft.Start is null) (draft.Start, draft.Notes["start"]) = (at.Hour * 60 + at.Minute, "assumed");
                if (value.Length > 10 && which == 1 && draft.End is null && draft.Minutes is null) (draft.End, draft.Notes["end"]) = (at.Hour * 60 + at.Minute, "assumed");
                some = true;
            }
            else if (!draft.Values.ContainsKey(field))
            {
                if (Target.Fields[field].Type != "reference")
                {
                    if (!long.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out _)) continue;
                    draft.Values[field] = value;
                }
                else
                {
                    if (Hits(new Words(value), [Target.Fields[field].To]) is not [{ } hit]) continue;
                    Put(draft, field, hit.Ids, []);
                }
                draft.Notes[field] = "assumed";
                some = true;
            }
        }
        return some;
    }

    // --- one step after the other --------------------------------------------------------------------------------------------
    private string Title(string entity, long id) => _records.All(entity, [new("id", id)], 1).FirstOrDefault() is { } r ? _records.TitleOf(entity, r) : "";

    private static DraftLine? Waiting(Draft d) => d.Lines.Find(l => Plan.Lines[l.Kind].From != "" && (l.Id == 0 || l.Minutes is null || (l.Place == "" && Plan.Lines[l.Kind].Place != "")));

    /// <summary>The values above this field that are known, as columns of the records to choose from.</summary>
    private static List<KeyValuePair<string, object?>> Fixed(Draft d, string field)
    {
        var e = Target;
        return e.Fields[field].FilterBy.Where(f => d.Values.ContainsKey(f.Key)).Select(f => new KeyValuePair<string, object?>(f.Value, long.Parse(d.Values[f.Key], CultureInfo.InvariantCulture))).ToList();
    }

    private void Choose(Draft d, string field, string value)
    {
        d.Asked = "";
        var id = long.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out var n) ? n : 0;
        if (field == "day") d.Day = DateOnly.TryParseExact(value, "yyyy-MM-dd", out _) ? value : "";
        else if (field == "move" && value.Length == 16 && DateTime.TryParse(value, CultureInfo.InvariantCulture, DateTimeStyles.None, out var to) && Moments(d) is var (from, until))
        {
            var end = to + (until - from);
            (d.Day, d.Start, d.EndDay, d.End, d.Minutes) = (Day(to), to.Hour * 60 + to.Minute, Day(end), end.Hour * 60 + end.Minute, null);
            foreach (var l in d.Lines.Where(l => Plan.Lines[l.Kind].Offer).ToList()) d.Lines.Remove(l);
            foreach (var f in Plan.Fields.Where(f => f.Offer)) d.Values.Remove(f.Field);
        }
        else if (field.StartsWith("line.", StringComparison.Ordinal) && int.TryParse(field[5..], out var kind) && kind >= 0 && kind < Plan.Lines.Count)
        {
            if (Plan.Lines[kind].From != "")
            {
                if (Waiting(d) is { } line) line.Id = id;
            }
            else
            {
                d.Lines.RemoveAll(l => l.Kind == kind);
                d.Notes.Remove(field);
                d.Lines.Add(new DraftLine { Kind = kind, Id = id });
            }
        }
        else if (Target.Fields.TryGetValue(field, out var f) && f.Type == "reference" && id > 0) Put(d, field, [id], []);
    }

    private static string Day(DateTime at) => at.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture);

    /// <summary>Start and end on the clock of the people who use the application, when both are known.</summary>
    private static (DateTime From, DateTime Until)? Moments(Draft d)
    {
        if (d.Day == "" || d.Start is not { } start) return null;
        var from = DateTime.ParseExact(d.Day, "yyyy-MM-dd", CultureInfo.InvariantCulture).AddMinutes(start);
        if (d.Minutes is { } minutes) return (from, from.AddMinutes(minutes));
        if (d.End is not { } end) return null;
        var until = DateTime.ParseExact(d.EndDay == "" ? d.Day : d.EndDay, "yyyy-MM-dd", CultureInfo.InvariantCulture).AddMinutes(end);
        return (from, until <= from && d.EndDay == "" ? until.AddDays(1) : until);
    }

    private static string Utc(DateTime local) => TimeZoneInfo.ConvertTimeToUtc(local, TimeZoneInfo.FindSystemTimeZoneById(Definition.All.Timezone)).ToString("yyyy-MM-dd'T'HH:mm:ss", CultureInfo.InvariantCulture);

    /// <summary>The draft as the values of a new record.</summary>
    private static Dictionary<string, JsonElement> Input(Draft d)
    {
        var made = d.Values.ToDictionary(v => v.Key, v => JsonSerializer.SerializeToElement(long.Parse(v.Value, CultureInfo.InvariantCulture)));
        if (Moments(d) is var (from, until)) (made[Times[0]], made[Times[1]]) = (JsonSerializer.SerializeToElement(Utc(from)), JsonSerializer.SerializeToElement(Utc(until)));
        else if (d.Day != "" && d.Start is { } start) made[Times[0]] = JsonSerializer.SerializeToElement(Utc(DateTime.ParseExact(d.Day, "yyyy-MM-dd", CultureInfo.InvariantCulture).AddMinutes(start)));
        return made;
    }

    /// <summary>A record that is chosen brings the values above it, and those of the same name: a vehicle its category and its version.</summary>
    private void Derive(Draft d, List<string> say)
    {
        foreach (var name in Plan.Fields.Select(f => f.Field).SelectMany(n => (List<string>)[n, .. Above(Target, n)]).Distinct().ToList())
        {
            if (!d.Values.TryGetValue(name, out var text) || Target.Fields[name] is not { Type: "reference" } f) continue;
            if (_records.All(f.To, [new("id", long.Parse(text, CultureInfo.InvariantCulture))], 1).FirstOrDefault() is not { } r)
            {
                d.Values.Remove(name);
                continue;
            }
            foreach (var (parent, column) in f.FilterBy) if (r[column] is long up) Take(parent, up);
            foreach (var (same, g) in Definition.Of(f.To).Fields)
            {
                if (g.Type == "reference" && Target.Fields.TryGetValue(same, out var mine) && mine.To == g.To && !d.Values.ContainsKey(same) && r[same] is long value) Take(same, value);
            }
        }
        foreach (var f in Plan.Fields.Where(f => d.Values.ContainsKey(f.Field) && Target.Fields[f.Field].Type == "reference"))
        {
            if (_records.Options(Plan.Entity, f.Field, Input(d), "", true).Count > 0 || f.Offer) continue;
            say.Add(T($"{Label(Target.Fields[f.Field])} no longer fits.", $"لم يعد مناسباً: {Label(Target.Fields[f.Field])}."));
            d.Values.Remove(f.Field);
        }

        void Take(string field, long id)
        {
            var text = id.ToString(CultureInfo.InvariantCulture);
            if (d.Values.GetValueOrDefault(field) == text) return;
            d.Values[field] = text;
            d.Among.Remove(field);
            d.Notes.Remove(field);
        }
    }

    private List<Offer> Choices(Draft d, string field)
    {
        var all = _records.Options(Plan.Entity, field, Input(d), "", true);
        return d.Among.TryGetValue(field, out var some) && all.Where(o => some.Contains(o.Id)).ToList() is { Count: > 0 } narrowed ? narrowed : all;
    }

    private Reply Next(Draft d, List<string> say)
    {
        Derive(d, say);
        foreach (var f in Plan.Fields)
        {
            var spec = Target.Fields[f.Field];
            if (f.Optional) continue;
            if (Times.IndexOf(f.Field) is >= 0 and var which)
            {
                var (missing, question) = d.Day == "" ? ("day", T("On which day?", "في أي يوم؟")) : d.Start is null ? ("start", T($"{Label(spec)}: at what time?", $"{Label(spec)}: في أي ساعة؟"))
                    : which == 1 && Moments(d) is null ? ("end", T($"{Label(spec)}: at what time?", $"{Label(spec)}: في أي ساعة؟")) : ("", "");
                if (missing == "") continue;
                var today = DateTime.ParseExact(Definition.Today(), "yyyy-MM-dd", CultureInfo.InvariantCulture);
                return Question(d, say, missing, question, missing == "day" ? [new(T("Today", "اليوم"), "day", Day(today)), new(T("Tomorrow", "غداً"), "day", Day(today.AddDays(1)))] : []);
            }
            if (d.Values.ContainsKey(f.Field)) continue;
            if (spec.Type != "reference") return Question(d, say, f.Field, $"{Label(spec)}?", []);
            var choices = Choices(d, f.Field);
            if (choices.Count == 0) return NothingFits(d, say, f.Field);
            if (choices.Count == 1 || f.Offer)
            {
                d.Values[f.Field] = choices[0].Id.ToString(CultureInfo.InvariantCulture);
                d.Notes[f.Field] = choices.Count == 1 ? "only" : "offered";
                Derive(d, say);
                continue;
            }
            // With many choices the one above comes first: the city before the station.
            var ask = f.Field;
            if (choices.Count > Shows && !d.Among.ContainsKey(f.Field))
            {
                foreach (var up in Enumerable.Reverse(Above(Target, f.Field)).Where(n => !d.Values.ContainsKey(n)))
                {
                    if (Choices(d, up) is not { Count: > 1 } above) continue;
                    (ask, choices) = (up, above);
                    break;
                }
            }
            return Question(d, say, ask, T($"Which {Label(Target.Fields[ask]).ToLowerInvariant()}?", $"ما {Label(Target.Fields[ask])}؟"), choices.Select(c => new Pick(c.Label, ask, c.Id.ToString(CultureInfo.InvariantCulture))).ToList());
        }
        if (Waiting(d) is { } line)
        {
            var l = Plan.Lines[line.Kind];
            var spec = Definition.Of(l.Entity).Fields[l.Field];
            if (line.Id == 0) return Question(d, say, $"line.{line.Kind}", $"{Label(spec)}?", _records.Options(l.Entity, l.Field, [], "", true).Select(o => new Pick(o.Label, $"line.{line.Kind}", o.Id.ToString(CultureInfo.InvariantCulture))).ToList());
            var name = Title(spec.To, line.Id);
            if (line.Minutes is null) return Question(d, say, "minutes", T($"{name}: how many minutes?", $"{name}: كم دقيقة؟"), []);
            return Question(d, say, "place", T($"{name}: at which place?", $"{name}: في أي مكان؟"), []);
        }
        return Propose(d, say);
    }

    private Reply Question(Draft d, List<string> say, string asked, string question, List<Pick> picks)
    {
        d.Asked = asked;
        if (picks.Count > Shows) say.Add(T($"There are {picks.Count} choices; you can also write the name.", $"هناك {picks.Count} خيارات؛ يمكنك أيضاً كتابة الاسم."));
        Log("prepare", _missing ? "UNAVAILABLE" : "ASKED", Plan.Entity, null, "", null);
        return Finished(new Reply { Say = string.Join(' ', say.Append(question)), Result = "ASKED", Draft = d, Picks = picks.Take(Shows * 2).ToList() });
    }

    // --- trying without writing ----------------------------------------------------------------------------------------------
    private sealed record Attempt(Shown? Made, List<Shown> Lines, ApiError? Refused, string Field, Dictionary<string, List<Offer>> Offers, ApiError? Later);

    private static string LinkOf(string line) => Definition.Of(line).Fields.First(f => f.Value.To == Plan.Entity && f.Value.Cascade).Key;

    /// <summary>The values of the lines. Lines with a time lie evenly between start and end.</summary>
    private static List<(int Kind, long Id, Dictionary<string, JsonElement> Values)> LinesOf(Draft d)
    {
        var made = new List<(int, long, Dictionary<string, JsonElement>)>();
        var timed = d.Lines.Where(l => Plan.Lines[l.Kind].From != "").ToList();
        foreach (var l in d.Lines)
        {
            var plan = Plan.Lines[l.Kind];
            var values = new Dictionary<string, JsonElement>(plan.Set) { [plan.Field] = JsonSerializer.SerializeToElement(l.Id) };
            if (plan.From != "" && Moments(d) is var (from, until))
            {
                var number = timed.IndexOf(l) + 1;
                var middle = from.AddMinutes((until - from).TotalMinutes * number / (timed.Count + 1) - (l.Minutes ?? 0) / 2.0);
                middle = middle.Date.AddMinutes(Math.Floor((middle - middle.Date).TotalMinutes / 5) * 5);
                values[plan.From] = JsonSerializer.SerializeToElement(Utc(middle));
                values[plan.To] = JsonSerializer.SerializeToElement(Utc(middle.AddMinutes(l.Minutes ?? 0)));
                if (plan.Number != "") values[plan.Number] = JsonSerializer.SerializeToElement(number);
                if (plan.Place != "") values[plan.Place] = JsonSerializer.SerializeToElement(l.Place);
            }
            made.Add((l.Kind, l.Id, values));
        }
        return made;
    }

    /// <summary>Makes the record with all rules and checks, looks at it, and takes it back. Nothing stays, also no number.</summary>
    private Attempt Try(Draft d) => _records.Trial(() =>
    {
        var offers = new Dictionary<string, List<Offer>>();
        var lines = new List<Shown>();
        long id;
        try
        {
            id = (long)_records.Create(Plan.Entity, Input(d))["id"]!;
        }
        catch (ApiError x) when (x.Status is not 403)
        {
            return new Attempt(null, lines, x, x.Fields.Keys.FirstOrDefault() ?? "", offers, null);
        }
        for (var i = 0; i < Plan.Lines.Count; i++)
        {
            var l = Plan.Lines[i];
            if (!l.Offer) continue;
            offers[$"line.{i}"] = Possible(l, id);
            if (d.Lines.Exists(x => x.Kind == i && x.Id > 0)) continue;
            var label = Label(Definition.Of(l.Entity).Fields[l.Field]);
            if (offers[$"line.{i}"].Count == 0) return new Attempt(null, lines, new ApiError(422, "check", $"No {label.ToLowerInvariant()} is free and eligible for this time.") { Arabic = $"لا يوجد {label} متاح ومؤهل في هذا الوقت." }, $"line.{i}", offers, null);
            d.Lines.RemoveAll(x => x.Kind == i);
            d.Lines.Add(new DraftLine { Kind = i, Id = offers[$"line.{i}"][0].Id });
            d.Notes[$"line.{i}"] = offers[$"line.{i}"].Count == 1 ? "only" : "offered";
        }
        foreach (var (kind, _, values) in LinesOf(d))
        {
            var plan = Plan.Lines[kind];
            values[LinkOf(plan.Entity)] = JsonSerializer.SerializeToElement(id);
            try
            {
                var fields = new[] { plan.Field, plan.Place, plan.From, plan.To }.Concat(plan.Set.Keys).Where(n => n != "").ToList();
                lines.Add(new Shown(plan.Entity, _records.Create(plan.Entity, values), d.Notes.TryGetValue($"line.{kind}", out var note) ? new() { [plan.Field] = note } : plan.From != "" ? new() { [plan.From] = "assumed" } : [], fields));
            }
            catch (ApiError x) when (x.Status is not 403)
            {
                return new Attempt(null, lines, x, $"line.{kind}", offers, null);
            }
        }
        ApiError? later = null;
        try
        {
            if (Plan.Ready != "") _records.Ready(Plan.Entity, id, Plan.Ready);
        }
        catch (ApiError x)
        {
            later = x;
        }
        var notes = d.Notes.Where(n => Target.Fields.ContainsKey(n.Key)).ToDictionary();
        if (d.Notes.ContainsKey("day") || d.Notes.ContainsKey("start")) notes[Times[0]] = "assumed";
        if (d.Notes.ContainsKey("end")) notes[Times[1]] = "assumed";
        var show = Plan.Fields.SelectMany(f => Enumerable.Reverse(Above(Target, f.Field)).Append(f.Field)).Distinct().ToList();
        return new Attempt(new Shown(Plan.Entity, _records.Get(Plan.Entity, id), notes, show), lines, null, "", offers, later);
    });

    /// <summary>The first choices of a line that every check accepts. The list of the form is longer: it cannot know the duty of a driver.</summary>
    private List<Offer> Possible(AskingLine l, long above)
    {
        var good = new List<Offer>();
        foreach (var o in _records.Options(l.Entity, l.Field, new() { [LinkOf(l.Entity)] = JsonSerializer.SerializeToElement(above) }, ""))
        {
            if (good.Count == 6) break;
            var refused = _records.Trial(() =>
            {
                try
                {
                    _records.Create(l.Entity, new(l.Set) { [l.Field] = JsonSerializer.SerializeToElement(o.Id), [LinkOf(l.Entity)] = JsonSerializer.SerializeToElement(above) });
                    return false;
                }
                catch (ApiError x) when (x.Status is not 403)
                {
                    return true;
                }
            });
            if (!refused) good.Add(o);
        }
        return good;
    }

    private Reply Propose(Draft d, List<string> say)
    {
        var tried = Try(d);
        if (tried.Refused is not null || tried.Later is not null) return NotPossible(d, say, tried);
        var input = JsonSerializer.Serialize(new Proposal(Input(d), LinesOf(d).Select(l => new ProposalLine(Plan.Lines[l.Kind].Entity, LinkOf(Plan.Lines[l.Kind].Entity), l.Values)).ToList()), Definition.Json);
        var title = ((Row)tried.Made!.Item)["values"] is Row values ? _records.TitleOf(Plan.Entity, Whole(values)) : "";
        var id = Log("prepare", "PROPOSED", Plan.Entity, null, title, input);
        say.Add(T("Please check the summary. Nothing is saved until you confirm it. You can also write what to change.", "يرجى مراجعة الملخص. لا يُحفظ شيء قبل تأكيدك. يمكنك أيضاً كتابة ما تريد تغييره."));
        var picks = new List<Pick>();
        foreach (var f in Plan.Fields.Where(f => f.Offer))
        {
            picks.AddRange(_records.Options(Plan.Entity, f.Field, Input(d), "").Where(o => o.Id.ToString(CultureInfo.InvariantCulture) != d.Values.GetValueOrDefault(f.Field)).Take(3).Select(o => new Pick($"{Label(Target.Fields[f.Field])}: {o.Label}", f.Field, o.Id.ToString(CultureInfo.InvariantCulture))));
        }
        foreach (var (key, all) in tried.Offers)
        {
            var l = Plan.Lines[int.Parse(key[5..], CultureInfo.InvariantCulture)];
            picks.AddRange(all.Where(o => !d.Lines.Exists(x => key == $"line.{x.Kind}" && x.Id == o.Id)).Take(3).Select(o => new Pick($"{Label(Definition.Of(l.Entity).Fields[l.Field])}: {o.Label}", key, o.Id.ToString(CultureInfo.InvariantCulture))));
        }
        return Finished(new Reply { Say = string.Join(' ', say), Result = "PROPOSED", Draft = d, Summary = [tried.Made, .. tried.Lines], Proposal = id, Picks = picks });
    }

    private static Row Whole(Row values)
    {
        var row = Target.Fields.Keys.ToDictionary(n => n, n => values.GetValueOrDefault(n));
        row["id"] = 0L;
        return row;
    }

    private sealed record ProposalLine(string Entity, string Link, Dictionary<string, JsonElement> Values);
    private sealed record Proposal(Dictionary<string, JsonElement> Values, List<ProposalLine> Lines);

    /// <summary>Writes the summary that the person has seen, and only the newest one.</summary>
    public object Confirm(long id)
    {
        if (!May(person, "use")) throw ApiError.Forbidden();
        return db.Transaction<object>(() =>
        {
            var r = db.Row($"SELECT * FROM {db.Locked("sys_assistant")} WHERE id = ? AND username = ?{db.Lock}", id, person.Username) ?? throw ApiError.NotFound();
            if ((string?)r["result"] == "CONFIRMED") return new { entity = r["entity"], id = r["record_id"], number = r["title"] };
            if ((string?)r["result"] != "PROPOSED" || db.Count(new Sql("FROM sys_assistant WHERE username = ? AND result = ? AND id > ?", person.Username, "PROPOSED", id)) > 0)
            {
                throw new ApiError(409, "old_summary", "There is a newer summary. Please confirm that one.") { Arabic = "يوجد ملخص أحدث. يرجى تأكيده." };
            }
            if (string.CompareOrdinal(Definition.Iso(r["at"]), Definition.Now(-86400)) < 0) throw new ApiError(409, "old_summary", "This summary is older than a day. Please prepare it again.") { Arabic = "مضى على هذا الملخص أكثر من يوم. يرجى تحضيره من جديد." };
            var p = JsonSerializer.Deserialize<Proposal>((string)r["proposal"]!, Definition.Json)!;
            var made = _records.Prepared((string)r["entity"]!, p.Values, p.Lines.Select(l => (l.Entity, l.Link, l.Values)).ToList());
            db.Run("UPDATE sys_assistant SET result = ?, record_id = ?, title = ? WHERE id = ?", "CONFIRMED", made["id"], made["number"], id);
            return new { entity = r["entity"], id = made["id"], number = made["number"] };
        });
    }

    /// <summary>It filled in the form in the page of the person, who saves it or not. Only the names of the fields are kept, not what was in them.</summary>
    public object Filled(string entity, List<string> fields, bool stopped)
    {
        if (!May(person, "use") || !Definition.All.Entities.TryGetValue(entity, out var e) || !person.Has(e.Access["create"])) throw ApiError.Forbidden();
        if (fields.Any(f => !e.Fields.ContainsKey(f))) throw new ApiError(422, "validation", "The request is not valid.");
        _request = string.Join(", ", fields.Distinct());
        Log("fill", stopped ? "STOPPED" : "FILLED", entity, null, "", null);
        return new { ok = true };
    }

    // --- reasons -------------------------------------------------------------------------------------------------------------
    private Reply NotPossible(Draft d, List<string> say, Attempt tried)
    {
        var why = (tried.Refused ?? tried.Later)!;
        var reply = new Reply { Result = "ANSWERED", Draft = d, Reasons = [new("", why.Body())] };
        foreach (var field in Plan.Fields.Where(f => f.Offer).Select(f => f.Field))
        {
            var now = d.Values.GetValueOrDefault(field);
            // Only what is really possible: each one is tried, and none more when the first ones fail for another reason than themselves.
            var (good, bad) = (0, 0);
            foreach (var o in _records.Options(Plan.Entity, field, Input(d), "").Where(o => o.Id.ToString(CultureInfo.InvariantCulture) != now))
            {
                if (good == 5 || bad == 3) break;
                var copy = Copy(d);
                copy.Values[field] = o.Id.ToString(CultureInfo.InvariantCulture);
                if (Try(copy) is { Refused: null, Later: null })
                {
                    reply.Picks.Add(new($"{Label(Target.Fields[field])}: {o.Label}", field, copy.Values[field]));
                    good++;
                }
                else bad++;
            }
        }
        foreach (var (key, all) in tried.Offers)
        {
            var l = Plan.Lines[int.Parse(key[5..], CultureInfo.InvariantCulture)];
            foreach (var o in all.Where(o => !d.Lines.Exists(x => key == $"line.{x.Kind}" && x.Id == o.Id)).Take(5)) reply.Picks.Add(new($"{Label(Definition.Of(l.Entity).Fields[l.Field])}: {o.Label}", key, o.Id.ToString(CultureInfo.InvariantCulture)));
        }
        say.Add(T("This is not possible as it is.", "هذا غير ممكن بهذا الشكل."));
        if (reply.Picks.Count == 0) Later(d, reply, say);
        else say.Add(T("These are possible instead:", "البدائل الممكنة:"));
        reply.Say = string.Join(' ', say);
        Log("prepare", "ANSWERED", Plan.Entity, null, why.Message, null);
        return Finished(reply);
    }

    /// <summary>Looks for the next time at which everything is possible.</summary>
    private void Later(Draft d, Reply reply, List<string> say)
    {
        if (Moments(d) is not var (from, _)) return;
        foreach (var by in new[] { 60, 120, 180, 240, 360, 480, 720, 1440, 2880, 4320 })
        {
            var copy = Copy(d);
            var to = from.AddMinutes(by).ToString("yyyy-MM-dd'T'HH:mm", CultureInfo.InvariantCulture);
            Choose(copy, "move", to);
            foreach (var f in Plan.Fields.Where(f => f.Offer)) if (Choices(copy, f.Field).FirstOrDefault() is { } o) copy.Values[f.Field] = o.Id.ToString(CultureInfo.InvariantCulture);
            if (Plan.Fields.Any(f => f.Offer && !copy.Values.ContainsKey(f.Field)) || Try(copy) is { Refused: not null } or { Later: not null }) continue;
            reply.Picks.Add(new(to.Replace('T', ' '), "move", to));
            say.Add(T("The next time at which it is possible:", "أقرب وقت ممكن:"));
            return;
        }
        say.Add(T("I found no other time within three days.", "لم أجد وقتاً آخر خلال ثلاثة أيام."));
    }

    private Reply NothingFits(Draft d, List<string> say, string field)
    {
        var reply = new Reply { Draft = d };
        var label = Label(Target.Fields[field]);
        say.Add(T($"{label}: nothing is possible with these values.", $"{label}: لا يوجد خيار ممكن بهذه القيم."));
        if (Ask(field).Offer) Reasons(d, field, 0, reply, say);
        reply.Say = string.Join(' ', say);
        Log("explain", "ANSWERED", Plan.Entity, null, "", null);
        return Finished(reply);
    }

    private Reply Explain(Words words, Draft draft)
    {
        var d = Copy(draft);
        d.Asked = "";
        var lines = d.Lines.Count(l => Plan.Lines[l.Kind].Offer);
        var line = Plan.Lines.FindIndex(l => l.Offer && Labels(Definition.Of(l.Entity).Fields[l.Field].To).Exists(x => words.Has(x)));
        foreach (var f in Plan.Fields.Where(f => f.Offer)) d.Values.Remove(f.Field);
        if (line < 0) d.Lines.RemoveAll(l => Plan.Lines[l.Kind].Offer);
        foreach (var w in Why) words.Take(w);
        Fill(ref words, d, "");
        if (line < 0) line = d.Lines.Find(l => Plan.Lines[l.Kind].Offer)?.Kind ?? -1;
        if (d.Day == "" || d.Start is null)
        {
            return Told("explain", "ASKED", T("For which day and time? For example: why is nothing free tomorrow at 9 AM?", "لأي يوم وساعة؟ مثال: لماذا لا يوجد شيء متاح غداً الساعة 9 صباحاً؟"), draft);
        }
        var say = new List<string>();
        if (Moments(d) is null)
        {
            d.Minutes = 60;
            say.Add(T("I looked at one hour from this time.", "نظرت إلى ساعة واحدة من هذا الوقت."));
        }
        var reply = new Reply { Draft = draft };
        var offer = Plan.Fields.Find(f => f.Offer)?.Field ?? "";
        var named = line >= 0 ? d.Lines.Find(l => l.Kind == line)?.Id ?? 0 : offer != "" && d.Values.TryGetValue(offer, out var v) ? long.Parse(v, CultureInfo.InvariantCulture) : 0;
        Derive(d, []);
        Reasons(d, line >= 0 ? $"line.{line}" : offer, named, reply, say);
        reply.Say = string.Join(' ', say);
        Log("explain", "ANSWERED", Plan.Entity, null, "", null);
        return Finished(reply);
    }

    /// <summary>The first choices for everything that the question leaves open, so that a trial has all it needs. The reasons then come only from the vehicle or the driver.</summary>
    private bool Complete(Draft d)
    {
        d.Lines.RemoveAll(l => Plan.Lines[l.Kind].From != "");
        foreach (var f in Plan.Fields.Where(f => !f.Optional && !f.Offer && Target.Fields[f.Field].Type == "reference"))
        {
            if (d.Values.ContainsKey(f.Field)) continue;
            foreach (var choice in Choices(d, f.Field).Take(6))
            {
                d.Values[f.Field] = choice.Id.ToString(CultureInfo.InvariantCulture);
                Derive(d, []);
                // The rules may refuse a pair, such as a city that a group does not serve; then the next one.
                if (Plan.Fields.Where(x => !x.Optional && !x.Offer).All(x => Times.Contains(x.Field) || d.Values.ContainsKey(x.Field)) && Base(d) is not null) continue;
                break;
            }
            if (!d.Values.ContainsKey(f.Field)) return false;
        }
        return Base(d) is null;

        ApiError? Base(Draft x) => _records.Trial(() =>
        {
            try
            {
                _records.Create(Plan.Entity, Input(x));
                return null;
            }
            catch (ApiError e) when (e.Status is not 403)
            {
                return e;
            }
        });
    }

    /// <summary>For each one that is not offered the reason of the server, and what is possible instead.</summary>
    private void Reasons(Draft given, string field, long named, Reply reply, List<string> say)
    {
        var d = Copy(given);
        var line = field.StartsWith("line.", StringComparison.Ordinal) ? int.Parse(field[5..], CultureInfo.InvariantCulture) : -1;
        var spec = line >= 0 ? Definition.Of(Plan.Lines[line].Entity).Fields[Plan.Lines[line].Field] : Target.Fields[field];
        foreach (var f in Plan.Fields.Where(f => f.Offer)) if (line >= 0 || f.Field == field) d.Values.Remove(f.Field);
        d.Lines.RemoveAll(l => Plan.Lines[l.Kind].Offer);
        var above = Above(Target, Plan.Fields.Find(f => f.Offer)?.Field ?? Plan.Fields[0].Field).FirstOrDefault();
        if (line >= 0 && above is not null && !d.Values.ContainsKey(above))
        {
            var label = Label(Target.Fields[above]);
            say.Add(T($"This depends on the {label.ToLowerInvariant()}. Please ask again and name it.", $"يعتمد ذلك على {label}. يرجى السؤال مرة أخرى مع ذكره."));
            reply.Result = "ASKED";
            return;
        }
        if (!Complete(d))
        {
            say.Add(T("The other values are not possible together, so I cannot say it for this case.", "القيم الأخرى غير ممكنة معاً، لذلك لا يمكنني تحديد السبب."));
            return;
        }
        List<Offer> offers;
        if (line < 0) offers = _records.Options(Plan.Entity, field, Input(d), "", true);
        else
        {
            offers = _records.Trial(() => Possible(Plan.Lines[line], (long)_records.Create(Plan.Entity, Input(d))["id"]!));
        }
        // All of the group, or those with the category and the other values that the person named.
        var there = Definition.Of(spec.To);
        var with = d.Values.Where(v => there.Fields.TryGetValue(v.Key, out var f) && f.To == Target.Fields[v.Key].To && f.Type == "reference")
            .Select(v => new KeyValuePair<string, object?>(v.Key, long.Parse(v.Value, CultureInfo.InvariantCulture))).ToList();
        var all = _records.All(spec.To, named > 0 ? [new("id", named)] : with, 100);
        foreach (var r in all.Where(r => !offers.Exists(o => o.Id == (long)r["id"]!)).Take(20))
        {
            var id = (long)r["id"]!;
            var title = _records.TitleOf(spec.To, r);
            var error = _records.Trial(() =>
            {
                try
                {
                    var input = Input(d);
                    if (line < 0) input[field] = JsonSerializer.SerializeToElement(id);
                    var made = (long)_records.Create(Plan.Entity, input)["id"]!;
                    if (line >= 0)
                    {
                        var l = Plan.Lines[line];
                        _records.Create(l.Entity, new(l.Set) { [l.Field] = JsonSerializer.SerializeToElement(id), [LinkOf(l.Entity)] = JsonSerializer.SerializeToElement(made) });
                    }
                    if (Plan.Ready != "") _records.Ready(Plan.Entity, made, Plan.Ready);
                    return null;
                }
                catch (ApiError x) when (x.Status is not 403)
                {
                    return x;
                }
            });
            if (error is null && offers.Count == 6 && line >= 0) continue;  // possible as well, but the list of offers is short
            if (reply.Reasons.Count == 10) break;
            if (error is null || (error.Code == "validation" && there.Workflow is not null))
            {
                var state = there.Workflow?.States.GetValueOrDefault((string?)r["sys_state"] ?? "");
                error = new ApiError(422, "check", state is null ? "It does not meet the conditions." : $"State: {state.Label}.") { Arabic = state is null ? "لا يستوفي الشروط." : $"الحالة: {state.LabelAr}." };
            }
            reply.Reasons.Add(new(title, error.Body()));
        }
        var none = reply.Reasons.Count == 0;
        if (none && named > 0 && all.Count > 0) say.Add(T($"{_records.TitleOf(spec.To, all[0])} is possible at this time.", $"{_records.TitleOf(spec.To, all[0])} متاح في هذا الوقت."));
        else if (all.Count == 0) say.Add(T("I have no data about this.", "لا توجد لدي بيانات عن ذلك."));
        else if (none) say.Add(T("Nothing stands in the way.", "لا يوجد مانع."));
        else say.Add(offers.Count > 0 ? T("Here are the reasons, and what is possible instead.", "فيما يلي الأسباب والبدائل الممكنة.") : T("Here are the reasons.", "فيما يلي الأسباب."));
        foreach (var o in offers.Take(6)) reply.Picks.Add(new($"{Label(spec)}: {o.Label}", field, o.Id.ToString(CultureInfo.InvariantCulture)));
        if (offers.Count == 0) Later(d, reply, say);
    }

    // --- questions and records -------------------------------------------------------------------------------------------------
    private Reply Refused((string Entity, long Id)? record)
    {
        var reply = Told("decide", "REFUSED", T("I cannot approve, authorize, sign in or decide anything. This decision needs a person. Please use the page of the record.", "لا يمكنني الموافقة أو الاعتماد أو تسجيل الحضور أو اتخاذ أي قرار. هذا القرار يتخذه شخص. يرجى استخدام صفحة السجل."),
            null, record?.Entity ?? "", record?.Id);
        if (record is { } r) reply.Links.Add(new(r.Entity, r.Id, Title(r.Entity, r.Id)));
        return reply;
    }

    private Reply Tell(string entity, long id)
    {
        var item = _records.Get(entity, id);
        var e = Definition.Of(entity);
        var reply = Told("tell", "ANSWERED", T("This is the record. Texts in it are shown as they were written.", "هذا هو السجل. تُعرض النصوص كما كُتبت."), null, entity, id);
        reply.Record = new(entity, item, [], e.Screen.Sections.SelectMany(s => s.Fields).ToList() is { Count: > 0 } all ? all : [.. e.Fields.Keys]);
        reply.Links.Add(new(entity, id, Title(entity, id)));
        return reply;
    }

    private static IEnumerable<string> StateWords(string entity, string key, State state) => new[] { state.Label, state.LabelAr }.Concat(Own.Words.GetValueOrDefault($"{entity}.{key}") ?? []).Where(x => x != "");

    private Reply? Question(Words words)
    {
        // Two tables can be named: buses under maintenance. A state of the table counts most, then its own name, then the first one.
        bool States(string n) => Definition.Of(n).Workflow?.States.Any(s => StateWords(n, s.Key, s.Value).Any(x => words.Has(x))) == true;
        var entity = Definition.All.Entities.Where(e => !e.Value.Screen.Hidden && person.Has(e.Value.Access["read"])).Select(e => e.Key)
            .SelectMany(n => Labels(n).Select(l => (n, l, at: words.Place(new Words(l), false)))).Where(x => x.at >= 0)
            .OrderByDescending(x => States(x.n)).ThenBy(x => Own.Words.GetValueOrDefault(x.n)?.Contains(x.l) == true).ThenBy(x => x.at).ThenByDescending(x => x.l.Length).FirstOrDefault().n;
        if (entity is null) return null;
        var e = Definition.Of(entity);
        var offer = Plan.Fields.Find(f => f.Offer && Target.Fields[f.Field].To == entity)?.Field;
        var free = words.Has("free") || words.Has("available") || words.Has("متاحه") || words.Has("متاح");
        var filter = new List<object>();
        var said = new List<string>();
        if (e.Workflow is { } flow)
        {
            var state = flow.States.SelectMany(s => StateWords(entity, s.Key, s.Value).Select(x => (s.Key, x)))
                .OrderByDescending(x => x.x.Length).FirstOrDefault(x => words.Has(x.x));
            if (state.Key is not null)
            {
                words.Take(state.x);
                filter.Add(new { field = "sys_state", op = "=", value = state.Key });
                said.Add(person.Arabic ? flow.States[state.Key].LabelAr : flow.States[state.Key].Label);
            }
        }
        var refs = e.Fields.Where(f => f.Value.Type == "reference" && f.Value.To != entity && person.Has(f.Value.ReadRoles)).ToList();
        var taken = new Dictionary<string, long>();
        foreach (var spot in Hits(words, refs.Select(f => f.Value.To)).GroupBy(h => h.At))
        {
            var fits = refs.Where(f => spot.Any(h => h.Entity == f.Value.To && h.Ids.Count == 1) && !taken.ContainsKey(f.Key)).Select(f => f.Key).ToList();
            var chosen = entity == Plan.Entity ? fits.Find(n => Plan.Fields.Exists(f => (f.Field == n || Above(Target, f.Field).Contains(n)) && f.After.Count > 0 && words.After(spot.Key, f.After))) ?? fits.FirstOrDefault() : fits.FirstOrDefault();
            if (chosen is null) continue;
            taken[chosen] = spot.First(h => h.Entity == e.Fields[chosen].To).Ids[0];
            filter.Add(new { field = chosen, op = "=", value = taken[chosen] });
            said.Add($"{Label(e.Fields[chosen])}: {Title(e.Fields[chosen].To, taken[chosen])}");
        }
        foreach (var l in Labels(entity)) words.Take(l);
        var day = words.Day(DateOnly.ParseExact(Definition.Today(), "yyyy-MM-dd", CultureInfo.InvariantCulture))?.Day;
        var clock = words.Clocks();
        if (free && offer is not null) return Free(offer, taken, day, clock);
        var date = e.Fields.TryGetValue(e.Screen.Sort, out var sorted) && sorted.Type is "date" or "datetime" ? e.Screen.Sort : entity == Plan.Entity ? Times[0] : "";
        if (day is { } on && date != "")
        {
            var from = on.ToDateTime(TimeOnly.MinValue);
            var whole = e.Fields[date].Type == "date";
            filter.Add(new { field = date, op = ">=", value = whole ? Day(from) : Utc(from) });
            filter.Add(new { field = date, op = "<", value = whole ? Day(from.AddDays(1)) : Utc(from.AddDays(1)) });
            said.Add($"{Label(e.Fields[date])}: {Day(from)}");
        }
        var left = words.NotUnderstood();
        var list = JsonSerializer.SerializeToElement(_records.List(entity, new Ask(filter.Select(f => JsonSerializer.SerializeToElement(f, Definition.Json)).ToList(), "", "", "", 1, 5)), Definition.Json);
        var total = list.GetProperty("total").GetInt64();
        var name = person.Arabic ? total == 1 ? e.LabelAr : e.PluralAr : total == 1 ? e.Label : e.Plural;
        var text = $"{total} {name}" + (said.Count > 0 ? $" ({string.Join(", ", said)})" : "") + T($", as of {Definition.Clock(Definition.Now())}.", $"، حتى {Definition.Clock(Definition.Now())}.");
        if (left.Count > 0) text += T($" I did not use: {string.Join(", ", left.Take(6))}.", $" لم أستخدم: {string.Join("، ", left.Take(6))}.");
        var reply = Told("question", "ANSWERED", text, null, entity);
        reply.Links.Add(new(entity, null, name, filter));
        return reply;
    }

    /// <summary>What nobody uses in a time. The choices of the form answer it, so everything named here can be booked.</summary>
    private Reply Free(string offer, Dictionary<string, long> taken, DateOnly? day, List<Words.Clock> clock)
    {
        var now = DateTime.ParseExact(Definition.Clock(Definition.Now()), "yyyy-MM-dd HH:mm", CultureInfo.InvariantCulture);
        var from = day is { } d ? d.ToDateTime(TimeOnly.MinValue).AddMinutes(clock.Count > 0 ? clock[0].Minutes : 0) : clock.Count > 0 ? now.Date.AddMinutes(clock[0].Minutes) : now;
        var until = clock.Count > 1 && clock[1].Minutes > clock[0].Minutes ? from.Date.AddMinutes(clock[1].Minutes) : day is not null && clock.Count == 0 ? from.AddDays(1) : from.AddHours(1);
        var known = taken.Where(t => Target.Fields.ContainsKey(t.Key)).ToDictionary(t => t.Key, t => JsonSerializer.SerializeToElement(t.Value));
        (known[Times[0]], known[Times[1]]) = (JsonSerializer.SerializeToElement(Utc(from)), JsonSerializer.SerializeToElement(Utc(until)));
        var all = _records.Options(Plan.Entity, offer, known, "", true);
        var e = Definition.Of(Target.Fields[offer].To);
        var many = all.Count == 100 ? T("at least 100", "100 على الأقل") : all.Count.ToString(CultureInfo.InvariantCulture);
        var span = $"{from:yyyy-MM-dd HH:mm} – {until:yyyy-MM-dd HH:mm}";
        var reply = Told("question", "ANSWERED", T($"{many} {(all.Count == 1 ? e.Label : e.Plural)} can be booked from {from:yyyy-MM-dd HH:mm} to {until:yyyy-MM-dd HH:mm}.", $"يمكن حجز {many} {e.PluralAr} ({span})."), null, Target.Fields[offer].To);
        reply.Links.AddRange(all.Take(Shows).Select(o => new Leads(Target.Fields[offer].To, o.Id, o.Label)));
        return reply;
    }

    // --- what it did -------------------------------------------------------------------------------------------------------------
    /// <summary>A request with the mark of the assistant tried something that only people do.</summary>
    public static void Tried(Database db, Person person, string what)
    {
        if (Definition.All.Assistant is null) return;
        db.Insert("sys_assistant", new()
        {
            ["at"] = Definition.Stored(Definition.Now()), ["username"] = person.Username, ["model"] = "", ["request"] = what.Length > 200 ? what[..200] : what, ["action"] = "decide", ["result"] = "REFUSED", ["entity"] = "", ["record_id"] = null,
            ["title"] = "", ["proposal"] = null,
        });
    }

    public static object Actions(Database db, Person person, string username, string result, string from, string until, int page)
    {
        if (!May(person, "see")) throw ApiError.Forbidden();
        var q = new Sql("FROM sys_assistant WHERE 1 = 1");
        if (username != "") q.Add(" AND username = ?", username);
        if (result != "") q.Add(" AND result = ?", result);
        foreach (var (at, op, days) in new[] { (from, ">=", 0), (until, "<", 1) })
        {
            if (DateTime.TryParseExact(at, "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out var day)) q.Add($" AND at {op} ?", Definition.Stored(Utc(day.AddDays(days))));
        }
        var rows = db.Rows(new Sql("SELECT * ").Add(q).Add(" ORDER BY id DESC").Add(db.Page(25, 25L * (Math.Max(1, page) - 1))));
        return new
        {
            total = db.Count(q),
            items = rows.Select(r => new
            {
                id = r["id"], at = Definition.Iso(r["at"]), username = r["username"], model = r["model"], request = r["request"], action = r["action"], result = r["result"], entity = r["entity"], record_id = r["record_id"], title = r["title"],
            }).ToList(),
        };
    }
}
