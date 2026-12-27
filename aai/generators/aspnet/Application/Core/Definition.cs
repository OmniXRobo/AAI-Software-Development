using System.Globalization;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace Application.Core;

public record Role(string Label, string LabelAr, List<string> Includes);
public record Module(string Key, string Label, string LabelAr, List<string> Entities);
public record Choice(JsonElement Value, string Label, string LabelAr);
public record Compute(string Op, List<string> Fields);
public record Rollup(string Entity, string Link, string? Field, string Fn);
public record Condition(string Field, string Op, JsonElement? Value, string? User);
public record Field(string Type, string Label, string LabelAr, string Help, string HelpAr, bool Required, int Length, JsonElement? Min, JsonElement? Max, int Precision, int Scale,
    List<Choice> Values, JsonElement? Default, bool Unique, string To, bool Cascade, List<string> ReadRoles, List<string> WriteRoles, Dictionary<string, string> FilterBy,
    List<Condition> Choices, string Sort, bool Descending, Compute? Compute, Rollup? Rollup, string Format, bool Given, List<string>? Period = null);
public record Section(string Title, string TitleAr, int Columns, List<string> Fields);
public record Screen(List<string> Columns, List<Section> Sections, string Sort, bool Descending, bool Hidden);
public record State(string Label, string LabelAr, bool Final, int Hours);
public record Step(string Label, string LabelAr, List<string> From, string To, List<string> Roles, bool Comment, bool Approvals);
public record Flow(string Key, Dictionary<string, State> States, Dictionary<string, Step> Transitions);
public record Reversal(List<string> States, List<string> Roles, List<string> Negate);
public record Total(string Entity, string Field, string Link);
/// <summary>A resource, such as a vehicle, that two records cannot use at the same time. <see cref="PeriodOf"/>: the period is in the record above.</summary>
public record Booking(string Resource, string From, string To, string PeriodOf, List<string> FreeStates, List<string> DraftStates, int GapMinutes);
/// <summary>A person can be limited to chosen records of this entity. <see cref="Required"/>: whoever has no choice sees nothing; otherwise no choice means all.</summary>
public record DataLimit(string Entity, bool Required);
public record Child(string Entity, string Field);
public record Entity(string Label, string LabelAr, string Plural, string PluralAr, List<string> Title, string Number, Dictionary<string, Field> Fields, List<List<string>> Unique,
    Dictionary<string, List<string>> Access, Dictionary<string, string> Scopes, Dictionary<string, List<Condition>> Filters, List<string> LockedStates, bool Attachments,
    Reversal? Reversal, Dictionary<string, string> Sources, bool Rules, Screen Screen, List<Total> Totals, List<Child> Children, Flow? Workflow, List<Booking>? Bookings = null,
    Dictionary<string, List<string>>? Limits = null);
public record Report(string Label, string LabelAr, string Entity, string GroupBy, string Measure, string Field, List<Condition> Where, List<string> Roles, string Chart, bool Dashboard);
public record Note(string Event, List<string> Roles, string Text, string TextAr);

/// <summary>The definition of this application, made from its approved blueprint (definition.json).</summary>
public record Definition(string Name, string NameAr, string Blueprint, List<string> Languages, string Currency, string Timezone, Dictionary<string, Role> Roles,
    Dictionary<string, Entity> Entities, List<Module> Modules, Dictionary<string, Report> Reports, List<Note> Notifications, List<DataLimit>? DataLimits = null)
{
    public static readonly JsonSerializerOptions Json = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
        Converters = { new JsonStringEnumConverter() },
    };

    public static readonly Definition All = JsonSerializer.Deserialize<Definition>(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "definition.json")), Json)
        ?? throw new InvalidOperationException("definition.json is empty.");

    private const string Seconds = "yyyy-MM-dd'T'HH:mm:ss";

    public static Entity Of(string name) => All.Entities.GetValueOrDefault(name) ?? throw ApiError.NotFound();

    /// <summary>The time in UTC, without a zone.</summary>
    public static string Now(long later = 0) => DateTime.UtcNow.AddSeconds(later).ToString(Seconds, CultureInfo.InvariantCulture);

    /// <summary>A time as the database keeps it.</summary>
    public static string? Stored(string? moment) => moment?.Replace('T', ' ');

    public static string? Iso(object? v) => v?.ToString()?.Replace(' ', 'T');

    /// <summary>A stored time on the clock of the people who use the application, for a message.</summary>
    public static string Clock(object? stored) => TimeZoneInfo.ConvertTimeFromUtc(Moment(stored), TimeZoneInfo.FindSystemTimeZoneById(All.Timezone)).ToString("yyyy-MM-dd HH:mm", CultureInfo.InvariantCulture);

    /// <summary>A stored time, moved by some minutes.</summary>
    public static string Moved(object? stored, int minutes) => Stored(Moment(stored).AddMinutes(minutes).ToString(Seconds, CultureInfo.InvariantCulture))!;

    private static DateTime Moment(object? stored) => DateTime.ParseExact(Iso(stored)![..19], Seconds, CultureInfo.InvariantCulture);

    /// <summary>The day of the people who use the application.</summary>
    public static string Today() => TimeZoneInfo.ConvertTimeFromUtc(DateTime.UtcNow, TimeZoneInfo.FindSystemTimeZoneById(All.Timezone)).ToString("yyyy-MM-dd", CultureInfo.InvariantCulture);

    /// <summary>A value of a request or of the definition as a plain object.</summary>
    public static object? Plain(JsonElement? e) => e?.ValueKind switch
    {
        null or JsonValueKind.Null or JsonValueKind.Undefined => null,
        JsonValueKind.True => true,
        JsonValueKind.False => false,
        JsonValueKind.String => e.Value.GetString(),
        JsonValueKind.Number => decimal.TryParse(e.Value.GetRawText(), NumberStyles.Float, CultureInfo.InvariantCulture, out var d) ? d.ToString(CultureInfo.InvariantCulture) : e.Value.GetRawText(),
        JsonValueKind.Array => e.Value.EnumerateArray().Select(x => Plain(x)).ToList(),
        _ => e.Value,
    };
}
