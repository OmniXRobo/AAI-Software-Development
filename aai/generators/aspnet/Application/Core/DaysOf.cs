using System.Globalization;
using Row = System.Collections.Generic.Dictionary<string, object?>;

namespace Application.Core;

/// <summary>How the days of people are counted. The first and the last day count, and weekends too.</summary>
public static class DaysOf
{
    public static DateOnly Date(object? stored) => DateOnly.ParseExact((string)stored!, "yyyy-MM-dd", CultureInfo.InvariantCulture);

    /// <summary>The days of a period that lie in this year.</summary>
    public static int In(int year, object? from, object? to)
    {
        var (first, last) = (Date(from), Date(to));
        if (first.Year < year) first = new DateOnly(year, 1, 1);
        if (last.Year > year) last = new DateOnly(year, 12, 31);
        return Math.Max(0, last.DayNumber - first.DayNumber + 1);
    }

    /// <summary>Only records that count: a refused one takes no days.</summary>
    public static Sql Counting(PersonDays d) => d.FreeStates.Count == 0 ? new Sql("")
        : new Sql(" AND (sys_state IS NULL OR NOT (").Add(Access.In("sys_state", [.. d.FreeStates])).Add("))");

    public static (string English, string Arabic) Named(Entity e, PersonDays d, string value)
    {
        var choice = d.Kind == "" ? null : e.Fields[d.Kind].Values.FirstOrDefault(v => Definition.Plain(v.Value)?.ToString() == value);
        return choice is null ? (e.Label, e.LabelAr) : ($"{e.Fields[d.Kind].Label}: {choice.Label}", $"{e.Fields[d.Kind].LabelAr}: {(choice.LabelAr == "" ? choice.Label : choice.LabelAr)}");
    }

    /// <summary>The days of every person and kind in one year: used, allowed and left. Without a limit the last two are empty.</summary>
    public static List<DayRow> Table(Database db, Entity e, PersonDays d, IEnumerable<Row> people, IEnumerable<Row> records, int year)
    {
        var of = records.ToLookup(r => (long)r["sys_owner"]!);
        List<string> kinds = d.Kind == "" ? [""] : [.. e.Fields[d.Kind].Values.Select(v => Definition.Plain(v.Value)!.ToString()!)];
        var rows = new List<DayRow>();
        foreach (var who in people)
        {
            foreach (var kind in kinds)
            {
                var used = of[(long)who["id"]!].Where(r => kind == "" || Equals(r[d.Kind], kind)).Sum(r => In(year, r[d.From], r[d.To]));
                int? most = d.Limits.FirstOrDefault(x => x.Value == kind) is { } limit ? Preferences.Of(db, limit.Setting, 0) : null;
                var choice = d.Kind == "" ? null : e.Fields[d.Kind].Values.First(v => Definition.Plain(v.Value)?.ToString() == kind);
                rows.Add(new((long)who["id"]!, (string)who["name"]!, choice?.Label ?? "", choice is null ? "" : choice.LabelAr == "" ? choice.Label : choice.LabelAr, used, most, most - used));
            }
        }
        return rows;
    }
}

public record DayRow(long Group, string Label, string Kind, string KindAr, int Value, int? Allowed, int? Left);
