#if PDF
using HarfBuzzSharp;
using SkiaSharp;
using SkiaSharp.HarfBuzz;

namespace Application.Core;

/// <summary>Tables as PDF files, A4 across, with joined Arabic letters and the font inside the file.</summary>
public static class Pdf
{
    private const float Wide = 842, High = 595, Edge = 32, Size = 8.5f, Line = 12, Pad = 4;
    private static readonly Lazy<SKTypeface> Plain = new(() => Font("Tajawal-Regular.ttf"));
    private static readonly Lazy<SKTypeface> Bold = new(() => Font("Tajawal-Bold.ttf"));

    private static SKTypeface Font(string name) => SKTypeface.FromFile(Path.Combine(AppContext.BaseDirectory, "Fonts", name)) ?? throw new InvalidOperationException($"The font {name} is missing.");

    private static bool Arabic(char c) => c is >= '\u0590' and <= '\u08FF' or >= '\uFB1D' and <= '\uFEFC';

    /// <summary>The parts of a line that run in one direction, in the order in which they stand from left to right.</summary>
    public static List<(string Text, bool Right)> Runs(string text, bool right)
    {
        var way = new bool?[text.Length];
        for (var i = 0; i < text.Length; i++) way[i] = Arabic(text[i]) ? true : char.IsLetterOrDigit(text[i]) ? false : null;
        for (var i = 0; i < way.Length; i++)
        {
            if (way[i] is not null) continue;
            var end = i;
            while (end < way.Length && way[end] is null) end++;
            bool? before = i == 0 ? null : way[i - 1], after = end == way.Length ? null : way[end];
            for (var k = i; k < end; k++) way[k] = before == after && before is not null ? before : right;  // signs between two parts of one direction belong to them
            i = end - 1;
        }
        var runs = new List<(string, bool)>();
        for (int i = 0, from = 0; i < text.Length; i++)
        {
            if (i + 1 < text.Length && way[i + 1] == way[from]) continue;
            runs.Add((text[from..(i + 1)], way[from]!.Value));
            from = i + 1;
        }
        if (right) runs.Reverse();
        return runs;
    }

    private sealed class Pen(SKTypeface face, float size) : IDisposable
    {
        private readonly SKShaper _shaper = new(face);
        public SKFont Font { get; } = new(face, size) { Subpixel = true };
        private readonly Dictionary<string, float> _known = [];

        private SKShaper.Result Shape(string text, bool right)
        {
            using var buffer = new HarfBuzzSharp.Buffer();
            buffer.AddUtf16(text);
            buffer.GuessSegmentProperties();
            buffer.Direction = right ? Direction.RightToLeft : Direction.LeftToRight;
            return _shaper.Shape(buffer, Font);
        }

        public float Width(string text)
        {
            if (!_known.TryGetValue(text, out var w)) _known[text] = w = Runs(text, false).Sum(r => Shape(r.Text, r.Right).Width);
            return w;
        }

        /// <summary>Each text has the direction of its first letter, as on the screen.</summary>
        public void Write(SKCanvas canvas, SKPaint ink, string text, float x, float y)
        {
            foreach (var (part, way) in Runs(text, Arabic(text.FirstOrDefault(char.IsLetter))))
            {
                var made = Shape(part, way);
                if (made.Codepoints.Length > 0)
                {
                    using var builder = new SKTextBlobBuilder();
                    builder.AddPositionedRun(made.Codepoints.Select(c => (ushort)c).ToArray(), Font, made.Points);
                    using var blob = builder.Build();
                    canvas.DrawText(blob, x, y, ink);
                }
                x += made.Width;
            }
        }

        /// <summary>The text in lines that fit; a word that is too long is cut.</summary>
        public List<string> Fold(string text, float width)
        {
            var lines = new List<string>();
            var now = "";
            foreach (var word in text.ReplaceLineEndings(" ").Split(' ', StringSplitOptions.RemoveEmptyEntries))
            {
                var next = now == "" ? word : now + " " + word;
                if (Width(next) <= width)
                {
                    now = next;
                    continue;
                }
                if (now != "") lines.Add(now);
                now = word;
                while (Width(now) > width && now.Length > 1)
                {
                    var fits = now.Length - 1;
                    while (fits > 1 && Width(now[..fits]) > width) fits--;
                    lines.Add(now[..fits]);
                    now = now[fits..];
                }
            }
            lines.Add(now);
            return lines;
        }

        public void Dispose()
        {
            _shaper.Dispose();
            Font.Dispose();
        }
    }

    public static byte[] Write(Table t)
    {
        using var plain = new Pen(Plain.Value, Size);
        using var bold = new Pen(Bold.Value, Size);
        using var large = new Pen(Bold.Value, 15);
        const float room = Wide - (2 * Edge);
        // Each column gets room for its longest text of the first rows; what is too much is taken from the widest ones.
        var wish = t.Columns.Select((c, i) => Math.Max(bold.Width(c.Label), t.Rows.Take(100).Select(r => plain.Width(t.Shown(i, r[i]))).DefaultIfEmpty(0).Max()) + (2 * Pad)).ToArray();
        var cap = wish.Max();
        while (wish.Sum(w => Math.Min(w, cap)) > room && cap > 20) cap -= 2;
        var part = wish.Select(w => Math.Min(w, cap)).ToArray();
        var scale = room / part.Sum();
        part = part.Select(w => w * scale).ToArray();
        var head = t.Columns.Select((c, i) => bold.Fold(c.Label, part[i] - (2 * Pad))).ToList();
        var headHigh = (head.Max(h => h.Count) * Line) + 6;
        var top = Edge + 22 + (t.About.Count * Line) + 8;
        var pages = new List<List<(List<List<string>> Cells, float High)>> { new() };
        var y = top + headHigh;
        foreach (var r in t.Rows)
        {
            var cells = r.Select((v, i) => plain.Fold(t.Shown(i, v), part[i] - (2 * Pad))).ToList();
            var high = (cells.Max(c => c.Count) * Line) + 4;
            if (y + high > High - Edge - 14 && pages[^1].Count > 0)
            {
                pages.Add([]);
                y = Edge + headHigh;
            }
            pages[^1].Add((cells, high));
            y += high;
        }
        using var file = new MemoryStream();
        using (var document = SKDocument.CreatePdf(file, new SKDocumentPdfMetadata { Title = t.Title, Creation = DateTime.UtcNow }))
        {
            using var ink = new SKPaint { Color = new SKColor(0x1A, 0x1F, 0x2B), IsAntialias = true };
            using var white = new SKPaint { Color = SKColors.White, IsAntialias = true };
            using var dark = new SKPaint { Color = new SKColor(0x1F, 0x3A, 0x5F) };
            using var band = new SKPaint { Color = new SKColor(0xF2, 0xF5, 0xF9) };
            for (var p = 0; p < pages.Count; p++)
            {
                var canvas = document.BeginPage(Wide, High);
                void Put(Pen pen, SKPaint paint, string text, float left, float width, float at, bool end)
                {
                    var toRight = end != t.RightToLeft;
                    pen.Write(canvas, paint, text, toRight ? left + width - pen.Width(text) : left, at);
                }
                var at = Edge;
                if (p == 0)
                {
                    Put(large, ink, t.Title, Edge, room, at + 12, false);
                    at += 22;
                    foreach (var a in t.About)
                    {
                        Put(plain, ink, plain.Fold(a, room)[0], Edge, room, at + 9, false);
                        at += Line;
                    }
                    at = top;
                }
                void Cells(List<List<string>> cells, float high, Pen pen, SKPaint paint, float down)
                {
                    var x = t.RightToLeft ? Wide - Edge : Edge;
                    for (var c = 0; c < cells.Count; c++)
                    {
                        if (t.RightToLeft) x -= part[c];
                        for (var l = 0; l < cells[c].Count; l++) Put(pen, paint, cells[c][l], x + Pad, part[c] - (2 * Pad), at + down + (l * Line), t.Columns[c].Kind == "number");
                        if (!t.RightToLeft) x += part[c];
                    }
                    at += high;
                }
                canvas.DrawRect(Edge, at, room, headHigh, dark);
                Cells(head, headHigh, bold, white, 12);
                for (var r = 0; r < pages[p].Count; r++)
                {
                    if (r % 2 == 1) canvas.DrawRect(Edge, at, room, pages[p][r].High, band);
                    Cells(pages[p][r].Cells, pages[p][r].High, plain, ink, 11);
                }
                Put(plain, ink, $"{p + 1} / {pages.Count}", Edge, room, High - Edge + 6, true);
                document.EndPage();
            }
            document.Close();
        }
        return file.ToArray();
    }
}
#endif
