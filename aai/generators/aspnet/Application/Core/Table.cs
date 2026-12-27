using System.Globalization;
using System.IO.Compression;
using System.Text;
using System.Xml;

namespace Application.Core;

/// <summary>One column of an exported table. Kind: text, number, date or datetime; Scale: digits after the point.</summary>
public sealed record Column(string Label, string Kind, int Scale = 0);

/// <summary>A table as it goes into a file: a title, some lines about it, columns and rows. Cells are text, decimal as text, or DateTime.</summary>
public sealed record Table(string Title, List<string> About, List<Column> Columns, List<object?[]> Rows, bool RightToLeft)
{
    public string Shown(int column, object? value) => value switch
    {
        null => "",
        DateTime t => t.ToString(Columns[column].Kind == "date" ? "yyyy-MM-dd" : "yyyy-MM-dd HH:mm", CultureInfo.InvariantCulture),
        _ when Columns[column].Kind == "number" => decimal.Parse(value.ToString()!, CultureInfo.InvariantCulture).ToString($"N{Columns[column].Scale}", CultureInfo.InvariantCulture),
        _ => value.ToString()!,
    };
}

/// <summary>Excel workbooks (Office Open XML), written without another library. Texts are stored as texts, so Excel never reads one as a formula.</summary>
public static class Xlsx
{
    private const string Main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
    private const string Office = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
    private const string Package = "http://schemas.openxmlformats.org/package/2006/relationships";
    private static readonly DateTime First = new(1899, 12, 30);

    public static byte[] Write(Table t)
    {
        using var file = new MemoryStream();
        using (var zip = new ZipArchive(file, ZipArchiveMode.Create, true))
        {
            void Text(string name, string text)
            {
                using var w = new StreamWriter(zip.CreateEntry(name).Open(), new UTF8Encoding(false));
                w.Write("<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>" + text);
            }
            const string kinds = "application/vnd.openxmlformats-officedocument.spreadsheetml.";
            Text("[Content_Types].xml", "<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\"><Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/>"
                + $"<Default Extension=\"xml\" ContentType=\"application/xml\"/><Override PartName=\"/xl/workbook.xml\" ContentType=\"{kinds}sheet.main+xml\"/>"
                + $"<Override PartName=\"/xl/worksheets/sheet1.xml\" ContentType=\"{kinds}worksheet+xml\"/><Override PartName=\"/xl/styles.xml\" ContentType=\"{kinds}styles+xml\"/></Types>");
            Text("_rels/.rels", $"<Relationships xmlns=\"{Package}\"><Relationship Id=\"rId1\" Type=\"{Office}/officeDocument\" Target=\"xl/workbook.xml\"/></Relationships>");
            Text("xl/workbook.xml", $"<workbook xmlns=\"{Main}\" xmlns:r=\"{Office}\"><sheets><sheet name=\"Data\" sheetId=\"1\" r:id=\"rId1\"/></sheets></workbook>");
            Text("xl/_rels/workbook.xml.rels", $"<Relationships xmlns=\"{Package}\"><Relationship Id=\"rId1\" Type=\"{Office}/worksheet\" Target=\"worksheets/sheet1.xml\"/><Relationship Id=\"rId2\" Type=\"{Office}/styles\" Target=\"styles.xml\"/></Relationships>");
            // Looks: 0 text, 1 head, 2 title, 3 date, 4 date with time, 5 and more: numbers with 0 to 6 digits after the point
            var formats = string.Concat(Enumerable.Range(0, 7).Select(i => $"<numFmt numFmtId=\"{172 + i}\" formatCode=\"#,##0{(i == 0 ? "" : "." + new string('0', i))}\"/>"));
            var looks = string.Concat(Enumerable.Range(0, 7).Select(i => $"<xf numFmtId=\"{172 + i}\" fontId=\"0\" fillId=\"0\" borderId=\"0\" xfId=\"0\" applyNumberFormat=\"1\"/>"));
            Text("xl/styles.xml", $"<styleSheet xmlns=\"{Main}\"><numFmts count=\"9\"><numFmt numFmtId=\"170\" formatCode=\"yyyy\\-mm\\-dd\"/><numFmt numFmtId=\"171\" formatCode=\"yyyy\\-mm\\-dd\\ hh:mm\"/>{formats}</numFmts>"
                + "<fonts count=\"3\"><font><sz val=\"11\"/><name val=\"Calibri\"/></font><font><b/><sz val=\"11\"/><color rgb=\"FFFFFFFF\"/><name val=\"Calibri\"/></font><font><b/><sz val=\"14\"/><name val=\"Calibri\"/></font></fonts>"
                + "<fills count=\"3\"><fill><patternFill patternType=\"none\"/></fill><fill><patternFill patternType=\"gray125\"/></fill><fill><patternFill patternType=\"solid\"><fgColor rgb=\"FF1F3A5F\"/></patternFill></fill></fills>"
                + "<borders count=\"1\"><border><left/><right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count=\"1\"><xf numFmtId=\"0\" fontId=\"0\" fillId=\"0\" borderId=\"0\"/></cellStyleXfs>"
                + "<cellXfs count=\"12\"><xf numFmtId=\"0\" fontId=\"0\" fillId=\"0\" borderId=\"0\" xfId=\"0\"/><xf numFmtId=\"0\" fontId=\"1\" fillId=\"2\" borderId=\"0\" xfId=\"0\" applyFont=\"1\" applyFill=\"1\"/>"
                + "<xf numFmtId=\"0\" fontId=\"2\" fillId=\"0\" borderId=\"0\" xfId=\"0\" applyFont=\"1\"/><xf numFmtId=\"170\" fontId=\"0\" fillId=\"0\" borderId=\"0\" xfId=\"0\" applyNumberFormat=\"1\"/>"
                + $"<xf numFmtId=\"171\" fontId=\"0\" fillId=\"0\" borderId=\"0\" xfId=\"0\" applyNumberFormat=\"1\"/>{looks}</cellXfs></styleSheet>");
            using var x = XmlWriter.Create(zip.CreateEntry("xl/worksheets/sheet1.xml").Open(), new XmlWriterSettings { Encoding = new UTF8Encoding(false), CloseOutput = true });
            Sheet(x, t);
        }
        return file.ToArray();
    }

    private static string Name(int column) => column < 26 ? ((char)('A' + column)).ToString() : Name((column / 26) - 1) + (char)('A' + (column % 26));

    private static void Sheet(XmlWriter x, Table t)
    {
        void Open(string name, params (string Key, object Value)[] given)
        {
            x.WriteStartElement(name, Main);
            foreach (var (k, v) in given) x.WriteAttributeString(k, Convert.ToString(v, CultureInfo.InvariantCulture));
        }
        void Alone(string name, params (string Key, object Value)[] given)
        {
            Open(name, given);
            x.WriteEndElement();
        }
        var line = 0;
        void Row(IEnumerable<(object? Value, int Look)> cells)
        {
            line++;
            Open("row", ("r", line));
            var c = 0;
            foreach (var (v, look) in cells)
            {
                var at = Name(c++) + line;
                if (v is null) continue;
                if (v is DateTime d) Number((d - First).TotalDays.ToString("R", CultureInfo.InvariantCulture));
                else if (look >= 5) Number(v.ToString()!);
                else
                {
                    Open("c", ("r", at), ("s", look), ("t", "inlineStr"));
                    Open("is");
                    Open("t");
                    x.WriteAttributeString("xml", "space", null, "preserve");
                    x.WriteString(string.Concat(v.ToString()!.EnumerateRunes().Where(r => r.Value is 9 or 10 or 13 or >= 32 and not (0xFFFE or 0xFFFF)).Take(32000)));
                    x.WriteEndElement();
                    x.WriteEndElement();
                    x.WriteEndElement();
                }

                void Number(string text)
                {
                    Open("c", ("r", at), ("s", look));
                    x.WriteElementString("v", Main, text);
                    x.WriteEndElement();
                }
            }
            x.WriteEndElement();
        }
        var head = t.About.Count + 3;
        x.WriteStartDocument(true);
        Open("worksheet");
        Open("sheetViews");
        Open("sheetView", ("rightToLeft", t.RightToLeft ? 1 : 0), ("workbookViewId", 0));
        Alone("pane", ("ySplit", head), ("topLeftCell", $"A{head + 1}"), ("activePane", "bottomLeft"), ("state", "frozen"));
        x.WriteEndElement();
        x.WriteEndElement();
        Open("cols");
        for (var c = 0; c < t.Columns.Count; c++)
        {
            var longest = t.Rows.Take(200).Select(r => t.Shown(c, r[c]).Length).Append(t.Columns[c].Label.Length + 2).Max();
            Alone("col", ("min", c + 1), ("max", c + 1), ("width", Math.Clamp(longest + 2, 10, 50)), ("customWidth", 1));
        }
        x.WriteEndElement();
        Open("sheetData");
        Row([(t.Title, 2)]);
        foreach (var a in t.About) Row([(a, 0)]);
        Row([]);
        Row(t.Columns.Select(c => ((object?)c.Label, 1)));
        var looks = t.Columns.Select(c => c.Kind switch { "date" => 3, "datetime" => 4, "number" => 5 + Math.Clamp(c.Scale, 0, 6), _ => 0 }).ToArray();
        foreach (var r in t.Rows) Row(r.Select((v, i) => (v, looks[i])));
        x.WriteEndElement();
        if (t.Rows.Count > 0) Alone("autoFilter", ("ref", $"A{head}:{Name(t.Columns.Count - 1)}{head + t.Rows.Count}"));
        Alone("pageSetup", ("orientation", "landscape"), ("paperSize", 9));
        x.WriteEndElement();
    }
}
