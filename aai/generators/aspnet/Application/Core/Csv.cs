using System.Text;
using System.Text.RegularExpressions;

namespace Application.Core;

/// <summary>Tables as CSV files (RFC 4180, UTF-8).</summary>
public static partial class Csv
{
    [GeneratedRegex(@"\A-?[0-9]+(\.[0-9]+)?\z")]
    private static partial Regex Number();

    /// <summary>A text that a spreadsheet would read as a formula gets a sign in front.</summary>
    public static string Line(IEnumerable<object?> cells) => string.Join(",", cells.Select(v =>
    {
        var text = v is bool b ? (b ? "true" : "false") : v?.ToString() ?? "";
        if (text != "" && "=+-@\t\r".Contains(text[0]) && !Number().IsMatch(text)) text = "'" + text;
        return text.IndexOfAny(['"', ',', '\r', '\n']) >= 0 ? "\"" + text.Replace("\"", "\"\"") + "\"" : text;
    })) + "\r\n";

    public static List<List<string>> Read(string given)
    {
        var text = given.TrimStart('\uFEFF').Replace("\r\n", "\n") + "\n";
        var rows = new List<List<string>>();
        var row = new List<string>();
        var cell = new StringBuilder();
        var quoted = false;
        for (var i = 0; i < text.Length; i++)
        {
            var c = text[i];
            if (quoted)
            {
                if (c != '"') cell.Append(c);
                else if (i + 1 < text.Length && text[i + 1] == '"')
                {
                    cell.Append('"');
                    i++;
                }
                else quoted = false;
            }
            else if (c == '"' && cell.Length == 0) quoted = true;
            else if (c is ',' or '\n')
            {
                row.Add(cell.ToString());
                cell.Clear();
                if (c == ',') continue;
                if (row is not [""]) rows.Add(row);
                row = [];
            }
            else cell.Append(c);
        }
        return rows;
    }
}
