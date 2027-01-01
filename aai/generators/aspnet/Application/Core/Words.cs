using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;

namespace Application.Core;

/// <summary>A sentence in English or Arabic as single words. It finds names, days, times and numbers by fixed rules, and remembers which words were understood.</summary>
public sealed partial class Words
{
    public sealed class Word(string raw, string plain)
    {
        public string Raw { get; } = raw;
        public string Plain { get; } = plain;
        /// <summary>two and ثلاثه as 2 and 3, for days, hours and spans. Names keep their words.</summary>
        public string Digits { get; } = Counted.GetValueOrDefault(plain, plain);
        public bool Used { get; set; }
        public HashSet<string> Forms { get; } = FormsOf(plain);
    }

    public sealed record Clock(int At, int Minutes, bool Sure);

    private static readonly Dictionary<string, string> Counted = new()
    {
        ["two"] = "2", ["three"] = "3", ["four"] = "4", ["five"] = "5", ["six"] = "6", ["seven"] = "7", ["eight"] = "8", ["nine"] = "9", ["ten"] = "10", ["eleven"] = "11", ["twelve"] = "12",
        ["ثلاثه"] = "3", ["ثلاث"] = "3", ["اربعه"] = "4", ["اربع"] = "4", ["خمسه"] = "5", ["خمس"] = "5", ["سته"] = "6", ["ست"] = "6", ["سبعه"] = "7", ["سبع"] = "7", ["ثمانيه"] = "8", ["ثماني"] = "8", ["تسعه"] = "9", ["تسع"] = "9", ["عشره"] = "10", ["عشر"] = "10",
        ["الواحده"] = "1", ["الثانيه"] = "2", ["الثالثه"] = "3", ["الرابعه"] = "4", ["الخامسه"] = "5", ["السادسه"] = "6", ["السابعه"] = "7", ["الثامنه"] = "8", ["التاسعه"] = "9", ["العاشره"] = "10",
    };

    private static readonly string[] Weekdays = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];
    private static readonly string[] WeekdaysAr = ["احد", "اثنين", "ثلاثاء", "اربعاء", "خميس", "جمعه", "سبت"];
    private static readonly string[] Months = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"];
    private static readonly string[] MonthsAr = ["يناير", "فبراير", "مارس", "ابريل", "مايو", "يونيو", "يوليو", "اغسطس", "سبتمبر", "اكتوبر", "نوفمبر", "ديسمبر"];
    private static readonly HashSet<string> Morning = ["am", "ص", "صباحا", "صباح", "morning"];
    private static readonly HashSet<string> Evening = ["pm", "م", "مساء", "ظهرا", "عصرا", "evening", "afternoon"];
    private static readonly HashSet<string> Minute = ["minute", "min", "دقيقه", "دقائق"];
    private static readonly HashSet<string> Hour = ["hour", "h", "hr", "ساعه", "ساعات"];
    private static readonly HashSet<string> BeforeTime = ["at", "ساعه", "until", "till", "by", "from", "to", "around", "حتى", "حتي", "الي", "من", "between", "and"];

    /// <summary>Words that say nothing about a value.</summary>
    private static readonly HashSet<string> Small =
    [
        "a", "an", "the", "and", "or", "of", "for", "with", "in", "on", "at", "to", "from", "by", "is", "are", "am", "be", "i", "me", "my", "we", "us", "our", "you", "it", "this", "that", "there", "please", "want", "need", "would",
        "like", "can", "could", "make", "create", "plan", "book", "prepare", "new", "available", "free", "next", "one", "will", "do", "does", "any", "some", "until", "till", "then", "also", "instead", "use", "take", "change",
        "set", "give", "show", "list", "how", "many", "which", "what", "why", "no", "not", "have", "has", "arrive", "arrival", "arriving", "leave", "leaving", "depart", "departure", "departing", "start", "starting", "end", "ending",
        "going", "go", "day", "date", "time", "clock", "o", "yes", "ok", "now", "hello", "hi", "thanks", "thank", "when", "where", "who", "all", "other", "another", "around", "between", "their", "them", "tell", "waiting", "wait",
        "انشا", "من", "الي", "في", "علي", "مع", "و", "او", "عن", "اريد", "اود", "ارجو", "رجاء", "انشئ", "انشاء", "جديده", "جديد", "متاح", "متاحه", "ساعه", "يوم", "حتى", "حتي", "هل", "كم", "عدد", "ما", "ماهي", "هي", "هو", "اي", "لماذا", "لا", "يوجد", "توجد", "وصول", "مغادره", "انطلاق", "اعرض", "عرض",
        "مدتها", "مده", "الان", "نعم", "شكرا", "مرحبا",
    ];

    [GeneratedRegex(@"[\p{L}\p{Mn}\p{Nd}\u0640]+(?:[-:./][\p{L}\p{Mn}\p{Nd}\u0640]+)*")]
    private static partial Regex Parts();

    [GeneratedRegex(@"\A(\d+)[- ]?(am|pm|h|hr|hrs|min|mins)\z")]
    private static partial Regex Glued();

    [GeneratedRegex(@"\A(\d{1,2}[:.]\d{2})(am|pm)\z")]
    private static partial Regex GluedTime();

    public List<Word> All { get; } = [];

    public Words(string text)
    {
        foreach (Match m in Parts().Matches(text))
        {
            foreach (var part in Split(m.Value)) All.Add(new Word(part, Simple(part) switch { "a.m" => "am", "p.m" => "pm", var plain => plain }));
        }
    }

    /// <summary>40-seat are two words, B40-01 is one.</summary>
    private static IEnumerable<string> Split(string raw)
    {
        var plain = Simple(raw);
        if (GluedTime().Match(plain) is { Success: true } t) return [t.Groups[1].Value, t.Groups[2].Value];
        if (Glued().Match(plain) is { Success: true } g) return [g.Groups[1].Value, g.Groups[2].Value];
        var parts = raw.Split('-');
        var words = parts.Skip(1).All(p => p.All(char.IsLetter)) && (parts[0].All(char.IsLetter) || parts[0].All(char.IsDigit));
        return parts.Length > 1 && words ? parts : [raw];
    }

    /// <summary>Small letters, digits 0 to 9, and one way of writing for the Arabic letters that people write differently.</summary>
    public static string Simple(string text)
    {
        var made = new StringBuilder();
        foreach (var c in text.ToLowerInvariant())
        {
            var kind = CharUnicodeInfo.GetUnicodeCategory(c);
            if (kind == UnicodeCategory.NonSpacingMark || c == '\u0640') continue;
            if (kind == UnicodeCategory.DecimalDigitNumber) made.Append((char)('0' + CharUnicodeInfo.GetDecimalDigitValue(c)));
            else made.Append(c switch { 'أ' or 'إ' or 'آ' or 'ٱ' => 'ا', 'ى' => 'ي', 'ة' => 'ه', _ => c });
        }
        return made.ToString();
    }

    /// <summary>The word itself, and without the ending of the plural or the short Arabic words that are written together with it.</summary>
    private static HashSet<string> FormsOf(string w)
    {
        var forms = new HashSet<string> { w };
        if (w.Length > 3 && w[^1] == 's' && w[^2] != 's')
        {
            forms.Add(w[..^1]);
            if (w.EndsWith("es", StringComparison.Ordinal)) forms.Add(w[..^2]);
        }
        foreach (var before in new[] { "وال", "بال", "لل", "ال", "و", "ب", "ل" })
        {
            if (w.Length - before.Length < 3 || !w.StartsWith(before, StringComparison.Ordinal)) continue;
            forms.Add(w[before.Length..]);
            if (before is "و" or "ب" or "ل" && w[1..].StartsWith("ال", StringComparison.Ordinal) && w.Length > 5) forms.Add(w[3..]);
        }
        return forms;
    }

    public static bool Same(Word a, Word b) => a.Forms.Overlaps(b.Forms);

    public bool Has(params string[] any) => any.Any(p => Place(new Words(p), false) >= 0);

    /// <summary>Where these words stand together, or -1.</summary>
    public int Place(Words name, bool onlyFree = true)
    {
        if (name.All.Count == 0) return -1;
        for (var i = 0; i + name.All.Count <= All.Count; i++)
        {
            if (Enumerable.Range(0, name.All.Count).All(k => !(onlyFree && All[i + k].Used) && Same(All[i + k], name.All[k]))) return i;
        }
        return -1;
    }

    public void Use(int at, int length)
    {
        for (var i = at; i < at + length; i++) All[i].Used = true;
    }

    /// <summary>Marks these words as understood wherever they stand.</summary>
    public bool Take(string phrase)
    {
        var name = new Words(phrase);
        var found = false;
        for (var at = Place(name); at >= 0; at = Place(name))
        {
            Use(at, name.All.Count);
            found = true;
        }
        return found;
    }

    /// <summary>Whether one of the words before this place is one of these. The Arabic l and b written together with the name count too.</summary>
    public bool After(int at, IEnumerable<string> words, int reach = 2)
    {
        foreach (var w in words.Select(Simple))
        {
            if (w.Length == 1 && w[0] > 127 && All[at].Plain.Length > 3 && All[at].Plain[0] == w[0]) return true;
            for (var i = at - 1; i >= Math.Max(0, at - reach); i--) if (All[i].Plain == w || (w.Length > 2 && All[i].Forms.Contains(w))) return true;
        }
        return false;
    }

    public List<string> NotUnderstood() => All.Where(w => !w.Used && w.Plain.Length > 1 && !w.Forms.Overlaps(Small)).Select(w => w.Raw).ToList();

    private static int Named(Word w, string[] english, string[] arabic) =>
        Array.FindIndex(english, n => w.Plain == n) is >= 0 and var e ? e : Array.FindIndex(arabic, n => w.Forms.Contains(n));

    private int? Whole(int at) => at >= 0 && at < All.Count && !All[at].Used && int.TryParse(All[at].Digits, NumberStyles.None, CultureInfo.InvariantCulture, out var n) ? n : null;

    /// <summary>A day that the sentence names. Sure is false when it had to be chosen, such as the Monday that comes next.</summary>
    public (DateOnly Day, bool Sure)? Day(DateOnly today)
    {
        for (var i = 0; i < All.Count; i++)
        {
            if (All[i].Used) continue;
            var w = All[i];
            if (DateOnly.TryParseExact(w.Plain, ["yyyy-MM-dd", "yyyy-M-d", "d/M/yyyy", "d.M.yyyy", "d-M-yyyy"], CultureInfo.InvariantCulture, DateTimeStyles.None, out var exact)) return Found(i, 1, exact, true);
            if (w.Plain is "today" or "tonight" || w.Forms.Contains("يوم") && w.Plain == "اليوم") return Found(i, 1, today, true);
            if ((w.Plain is "after" && Next(i, 1, "tomorrow")) || (w.Plain == "بعد" && Next(i, 1, "غد")))
            {
                var from = i >= 2 && All[i - 1].Plain == "day" ? i - 1 : i;
                return Found(from, i + 2 - from, today.AddDays(2), true);
            }
            if (w.Plain is "tomorrow" or "غدا" or "غد" or "بكره" or "بكرا") return Found(i, 1, today.AddDays(1), true);
            if (w.Plain == "بعد" && (Next(i, 1, "يومين") || Next(i, 1, "يومان"))) return Found(i, 2, today.AddDays(2), true);
            if (w.Plain is "in" or "بعد" && Whole(i + 1) is { } days and < 400 && i + 2 < All.Count && All[i + 2].Forms.Overlaps(["day", "يوم", "ايام"])) return Found(i, 3, today.AddDays(days), true);
            if (Named(w, Weekdays, WeekdaysAr) is >= 0 and var weekday) return Found(i, 1, today.AddDays((weekday - (int)today.DayOfWeek + 6) % 7 + 1), false);
            var month = Named(w, Months, MonthsAr);
            if (month < 0 && w.Plain.Length == 3) month = Array.FindIndex(Months, m => m.StartsWith(w.Plain, StringComparison.Ordinal));
            if (month < 0) continue;
            var (first, length) = Number(i - 1) is not null ? (i - 1, 2) : (i, 2);
            if (Number(first == i ? i + 1 : first) is not { } day) continue;
            var year = Whole(i + (first == i ? 2 : 1)) is { } y and > 2000 and < 2200 ? y : 0;
            if (year > 0) length++;
            if (day < 1 || day > DateTime.DaysInMonth(year > 0 ? year : 2028, month + 1)) continue;
            var made = new DateOnly(year > 0 ? year : today.Year, month + 1, Math.Min(day, DateTime.DaysInMonth(year > 0 ? year : today.Year, month + 1)));
            return Found(first, length, year == 0 && made < today ? made.AddYears(1) : made, year > 0);
        }
        return null;

        bool Next(int at, int by, string word) => at + by < All.Count && All[at + by].Plain == word;
        int? Number(int at) => at >= 0 && at < All.Count && !All[at].Used && int.TryParse(Regex.Replace(All[at].Plain, @"(?<=\d)(st|nd|rd|th)\z", ""), out var n) && n is > 0 and < 32 ? n : null;
        (DateOnly, bool) Found(int at, int length, DateOnly day, bool sure)
        {
            Use(at, length);
            return (day, sure);
        }
    }

    /// <summary>The next span of time, such as 30 minutes or an hour and where it stands.</summary>
    public (int At, int Length, int Minutes)? Span()
    {
        for (var i = 0; i < All.Count; i++)
        {
            if (All[i].Used) continue;
            if (All[i].Plain == "ساعتين" || All[i].Plain == "ساعتان") return (i, 1, 120);
            if (All[i].Forms.Contains("نصف") && i + 1 < All.Count && All[i + 1].Forms.Contains("ساعه")) return (i, 2, 30);
            if (All[i].Plain == "half" && i + 1 < All.Count && All[i + 1].Plain is "hour" or "an") return (i, All[i + 1].Plain == "an" ? 3 : 2, 30);
            if (i + 1 >= All.Count || All[i + 1].Used) continue;
            var unit = All[i + 1].Plain == "ساعه" ? 60 : All[i + 1].Forms.Overlaps(Minute) ? 1 : All[i + 1].Forms.Overlaps(Hour) && !All[i + 1].Plain.StartsWith("ال", StringComparison.Ordinal) ? 60 : 0;
            if (unit == 0) continue;
            if (All[i].Plain is "an" or "one" && unit == 60) return (i, 2, 60);
            if (decimal.TryParse(All[i].Digits, NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture, out var n) && n is > 0 and < 5000) return (i, 2, (int)Math.Round(n * unit));
        }
        return null;
    }

    /// <summary>Times on the clock. A bare number counts only after a word such as at. Sure is false when nothing says whether it is morning or evening.</summary>
    public List<Clock> Clocks()
    {
        var found = new List<Clock>();
        for (var i = 0; i < All.Count; i++)
        {
            if (All[i].Used) continue;
            var w = All[i].Digits;
            if (w is "noon" or "midday" || (w == "midnight")) found.Add(new(i, w == "midnight" ? 0 : 720, true));
            else if (Regex.Match(w, @"\A([01]?\d|2[0-3])([:.]([0-5]\d))?\z") is { Success: true } m)
            {
                var (hour, minute) = (int.Parse(m.Groups[1].Value), m.Groups[3].Success ? int.Parse(m.Groups[3].Value) : 0);
                var half = Enumerable.Range(i + 1, 4).Where(k => k < All.Count).TakeWhile(k => k == i + 1 || !char.IsDigit(All[k].Digits[0]))
                    .FirstOrDefault(k => All[k].Forms.Overlaps(Morning) || All[k].Forms.Overlaps(Evening), -1);
                var follows = i + 1 < All.Count ? All[i + 1].Plain : "";
                var bare = !m.Groups[2].Success;
                if (bare && half != i + 1 && follows is not ("o" or "clock") && !(i > 0 && (All[i - 1].Forms.Overlaps(BeforeTime)) && (i + 1 == All.Count || All[i + 1].Used || All[i + 1].Forms.Overlaps(Small) || half >= 0))) continue;
                if (bare && w.Length > 2) continue;
                if (half >= 0 && hour <= 12)
                {
                    hour = All[half].Forms.Overlaps(Evening) ? hour % 12 + 12 : hour % 12;
                    All[half].Used = true;
                }
                if (follows is "o" or "clock") Use(i + 1, follows == "o" && i + 2 < All.Count && All[i + 2].Plain == "clock" ? 2 : 1);
                found.Add(new(i, hour * 60 + minute, half >= 0 || !bare || hour > 12));
            }
            else continue;
            All[i].Used = true;
        }
        // In "from 8 to 10 PM" the first time belongs to the same half of the day.
        for (var k = found.Count - 2; k >= 0; k--)
        {
            if (!found[k].Sure && found[k + 1].Sure && found[k + 1].At - found[k].At <= 3 && found[k].Minutes + 720 < found[k + 1].Minutes && found[k].Minutes >= 60) found[k] = found[k] with { Minutes = found[k].Minutes + 720, Sure = true };
        }
        return found;
    }

    /// <summary>A number that stands beside one of these words, such as 40 seats.</summary>
    public long? Beside(IEnumerable<string> words)
    {
        var known = words.Select(w => new Word(w, Simple(w))).ToList();
        for (var i = 0; i < All.Count; i++)
        {
            if (All[i].Used || !known.Any(k => Same(All[i], k))) continue;
            foreach (var at in new[] { i - 1, i + 1 })
            {
                if (Whole(at) is not { } n) continue;
                Use(Math.Min(at, i), 2);
                return n;
            }
        }
        return null;
    }

    [GeneratedRegex(@"(?i)(\b(?:pass ?word|pass ?code|codes?|pin|token|secret|otp)\b|رمز|الرمز|كلمة السر|كلمة المرور)(\s*(?:is|was|:|=|هو|هي)?\s*)([^\s,;]*\p{Nd}[^\s,;]*(?:\s+\p{Nd}+)*|(?<=[:=]\s*)\S+)")]
    private static partial Regex Told();

    [GeneratedRegex(@"(?<![\p{L}\p{Nd}\-/:.+])\+?\p{Nd}{5,}(?![\p{L}\p{Nd}\-/:])")]
    private static partial Regex Long();

    /// <summary>Takes codes, passwords and long numbers out of a text. Codes tells whether there was something that looks like a code.</summary>
    public static (string Clean, bool Codes) WithoutCodes(string text)
    {
        var clean = Long().Replace(Told().Replace(text, "$1 …"), "…").Trim();
        return (clean.Length > 500 ? clean[..500] : clean, clean.Contains('…') && !text.Contains('…'));
    }
}
