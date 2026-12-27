namespace Application.Core;

/// <summary>The manual of this application, and questions about it. An answer is always a part of the manual as it was written; nothing is made up.</summary>
public static class Manual
{
    /// <summary>Words of a question that say nothing about what is asked.</summary>
    private static readonly HashSet<string> Empty =
    [
        "a", "an", "the", "and", "or", "of", "for", "with", "in", "on", "at", "to", "from", "by", "is", "are", "be", "i", "me", "my", "we", "us", "our", "you", "it", "this", "that", "please", "want", "need", "how", "do", "does", "can",
        "could", "should", "must", "what", "where", "when", "who", "which", "will", "would", "have", "has", "get", "there", "if", "tell", "explain", "help", "way",
        "كيف", "من", "الي", "في", "علي", "مع", "و", "او", "عن", "اريد", "يمكنني", "هل", "ما", "ماذا", "اين", "متي", "هذا", "هذه", "ان", "يجب", "استطيع", "اقوم", "يتم",
    ];

    private static readonly List<(Part Part, List<HashSet<string>> Name, List<HashSet<string>> Text)> Known = (Definition.All.Manual ?? []).Select(p => (p,
        Forms([p.Title, p.TitleAr, .. p.Words]), Forms([.. p.Steps, .. p.StepsAr]))).ToList();

    private static List<HashSet<string>> Forms(IEnumerable<string> texts) => texts.SelectMany(t => new Words(t).All).Where(w => !Empty.Contains(w.Plain)).Select(Wide).ToList();

    /// <summary>A question says "signing" or "أسجل" where the manual says "sign" or "تسجيل": the forms of a word, and for Arabic also its letters without the weak ones.</summary>
    private static HashSet<string> Wide(Words.Word w)
    {
        var forms = new HashSet<string>(w.Forms);
        foreach (var f in w.Forms)
        {
            if (f[0] > 127)
            {
                var root = string.Concat(f.Where(c => !"اويءئؤه".Contains(c)));
                if (root.Length > 3 && "تنم".Contains(root[0])) root = root[1..];
                if (root.Length >= 3) forms.Add("√" + root);
            }
            else if (f.Length > 5 && f.EndsWith("ing", StringComparison.Ordinal)) forms.UnionWith([f[..^3], f[..^3] + "e"]);
            else if (f.Length > 4 && f.EndsWith("ed", StringComparison.Ordinal)) forms.UnionWith([f[..^2], f[..^1]]);
        }
        return forms;
    }

    public static bool On => Known.Count > 0;

    /// <summary>All parts, those for the roles of this person first.</summary>
    public static object All(Person person) => new { parts = Known.OrderBy(k => Own(k.Part, person) ? 0 : 1).Select(k => Shown(k.Part, person)).ToList() };

    private static bool Own(Part p, Person person) => p.Roles.Count == 0 || person.Has(p.Roles);

    private static object Shown(Part p, Person person) => new { p.Key, p.Title, p.TitleAr, p.Steps, p.StepsAr, own = Own(p, person) };

    /// <summary>The parts that answer a question, or none. Each word counts more the fewer parts have it, and a word that the manual does not know speaks against every part.</summary>
    public static List<Part> Find(string question, Person person)
    {
        var words = new Words(question).All.Where(w => !Empty.Contains(w.Plain)).DistinctBy(w => w.Plain).Select(Wide).ToList();
        if (words.Count == 0) return [];
        var weights = words.Select(w => Math.Log(1 + Known.Count / (0.5 + Known.Count(k => k.Name.Concat(k.Text).Any(w.Overlaps))))).ToList();
        var points = Known.Select(k => (k.Part, Points: words.Select((w, i) => weights[i] * (k.Name.Any(w.Overlaps) ? 1 : k.Text.Any(w.Overlaps) ? 0.5 : 0)).Sum() / weights.Sum()))
            .Select(x => (x.Part, Points: x.Points + (Own(x.Part, person) ? 0.01 : 0))).OrderByDescending(x => x.Points).ToList();
        return points.Where(x => x.Points >= 0.55 && x.Points >= points[0].Points * 0.9).Take(3).Select(x => x.Part).ToList();
    }

    public static object Ask(string question, Person person)
    {
        if (!On) throw ApiError.NotFound();
        if (question.Trim().Length is 0 or > 500) throw ApiError.Invalid(new() { ["text"] = question.Trim() == "" ? "required" : "too_long" });
        var parts = Find(Words.WithoutCodes(question).Clean, person);
        return new { found = parts.Count > 0, parts = parts.Select(p => Shown(p, person)).ToList() };
    }
}
