using System.Globalization;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace Application.Core;

public record Role(string Label, string LabelAr, List<string> Includes, bool Closed = false);
public record Module(string Key, string Label, string LabelAr, List<string> Entities);
public record Choice(JsonElement Value, string Label, string LabelAr);
public record Compute(string Op, List<string> Fields);
/// <summary>Filled: only the lines below where this field has a value count.</summary>
public record Rollup(string Entity, string Link, string? Field, string Fn, string? Filled = null);
/// <summary>A time relative to now: minutes for a time, days for a date. <see cref="Before"/>: the setting lies in the past.</summary>
public record Relative(int Add = 0, string? Setting = null, bool Before = false);
/// <summary>Field can lead to another record, such as vehicle.state. <see cref="Via"/>: the condition is about a line below, such as crew.trip, or with <see cref="All"/> about several
/// values of one line. <see cref="Of"/>: it is about the record in this reference. <see cref="None"/>: no such record. <see cref="Path"/>: the value comes from the record that is checked.</summary>
/// <summary>Moves the value of a path: by a fixed number, a setting and a number of the record that is checked, all in the same unit.</summary>
public record Shift(int Add = 0, string? Setting = null, string? Path = null, string Unit = "minutes", bool Before = false);
public record Condition(string Field = "", string Op = "", JsonElement? Value = null, string? User = null, string? Via = null, string? Of = null, List<Condition>? All = null, bool None = false,
    string? Path = null, Relative? Now = null, Shift? Plus = null, string? Setting = null)
{
    /// <summary>What <see cref="Path"/> leads to.</summary>
    [JsonIgnore]
    public (Field? Field, object? Value) Bound { get; init; }

    /// <summary>Whether the condition compares with the record that is checked.</summary>
    public bool Compares() => Path is not null || All?.Any(c => c.Compares()) == true;
}
/// <summary>The value comes from the record that a reference leads to: when nothing is entered, or always.</summary>
public record Taken(string From, bool Always);
public record Field(string Type, string Label, string LabelAr, string Help, string HelpAr, bool Required, int Length, JsonElement? Min, JsonElement? Max, int Precision, int Scale,
    List<Choice> Values, JsonElement? Default, bool Unique, string To, bool Cascade, List<string> ReadRoles, List<string> WriteRoles, Dictionary<string, string> FilterBy,
    List<Condition> Choices, string Sort, bool Descending, Compute? Compute, Rollup? Rollup, string Format, bool Given, List<string>? Period = null, Taken? Take = null, bool OfferOnly = false,
    string? Numbered = null, string? After = null, Series? Series = null);
/// <summary>A name that nobody entered is the next free one of a series, such as the call sign FALCON-0042.</summary>
public record Series(string Prefix, int Digits);
public record Section(string Title, string TitleAr, int Columns, List<string> Fields);
public record Screen(List<string> Columns, List<Section> Sections, string Sort, bool Descending, bool Hidden);
public record State(string Label, string LabelAr, bool Final, int Hours);
public record Step(string Label, string LabelAr, List<string> From, string To, List<string> Roles, bool Comment, bool Approvals);
public record Flow(string Key, Dictionary<string, State> States, Dictionary<string, Step> Transitions);
public record Reversal(List<string> States, List<string> Roles, List<string> Negate);
public record Total(string Entity, string Field, string Link);
/// <summary>A resource, such as a vehicle, that two records cannot use at the same time. <see cref="PeriodOf"/>: the period is in the record above.</summary>
public record Booking(string Resource, string From, string To, string PeriodOf, List<string> FreeStates, List<string> DraftStates, int GapMinutes, string? GapSetting = null, Over? Over = null);
/// <summary>A use that somebody may lay over others after a question, such as the leave of a driver who is planned already. The records below it show the label, and their people get the text.</summary>
public record Over(string Label, string LabelAr, List<string> Roles, List<Who> People, string Text, string TextAr);
/// <summary>The number of a record comes from a format in the record it refers to, and is counted for each of them.</summary>
public record NumberBy(string Link, string Format);
public record Stamp(string? At, string? By, string? Note = null);
public record Opening(string Before, int Minutes, string Setting);
/// <summary>What a step of the workflow asks for and writes besides the new state.</summary>
public record StepOptions(bool Code, List<string> Fields, List<string> Required, List<string> Clear, Stamp Stamp, Opening? Opens, Dictionary<string, string>? Below = null, List<Written>? Records = null);
/// <summary>A row that a step writes into another table, such as the decision of an officer. A value is fixed, or one of $now, $person, $comment, $action, $from, $to, $field.name.</summary>
public record Written(string Entity, string Link, Dictionary<string, JsonElement> Values);
/// <summary>A record of another table must exist, for example a licence that is valid from the first to the last day.</summary>
public record Check(string Key, string Table, Dictionary<string, string> Match, List<Condition> Where, string Latest, string ValidFrom, string ValidTo, string From, string To,
    List<string> Steps, List<string> AboveSteps, string Message, string MessageAr, string Link, string Above, int AtLeast, int? AtMost = null, List<Condition>? When = null,
    List<string>? Changed = null, bool Others = false, bool OnlySteps = false, List<string>? UnlessNone = null, string Override = "");
/// <summary>These people change a line, such as the driver, also while the record above is closed for changes, in these states.</summary>
public record Replacing(List<string> States, List<string> Roles);
/// <summary>How long a resource, such as a driver, may work in any period of so many minutes, or in any row of so many days.</summary>
public record Hours(string Key, string Resource, string PeriodOf, string From, string To, string RealFrom, string RealTo, string Less, int Minutes, int Days, string Setting,
    List<string> FreeStates, List<string> Steps, string Message, string MessageAr);
/// <summary>Whole days that a person asks for, such as leave: never the same day twice, and not more days in a year than a setting says.</summary>
public record PersonDays(string From, string To, List<string> FreeStates, bool Apart, string Kind, List<DayLimit> Limits);
/// <summary>The setting holds the days of a year. <paramref name="Value"/>: only days of this kind count; empty: all.</summary>
public record DayLimit(string Setting, string Value);
/// <summary>A change here makes a step of the record above.</summary>
public record Move(string On, string Link, string Action, List<Condition> When, List<Condition> Every, List<string> UnlessStates, Dictionary<string, string> Set, bool SetFilled = false, List<Condition>? Among = null);
public record Setting(string Label, string LabelAr, string Help, string HelpAr, int Default, int Minimum, int Maximum, bool SecondPerson);
/// <summary>A person can be limited to chosen records of this entity. <see cref="Required"/>: whoever has no choice sees nothing; otherwise no choice means all.</summary>
public record DataLimit(string Entity, bool Required);
public record Child(string Entity, string Field);
/// <summary>People can copy a record to another start. All its times and those of the lines move with <see cref="From"/>.</summary>
public record Copying(string From, List<string> Lines);
public record Entity(string Label, string LabelAr, string Plural, string PluralAr, List<string> Title, string Number, Dictionary<string, Field> Fields, List<List<string>> Unique,
    Dictionary<string, List<string>> Access, Dictionary<string, string> Scopes, Dictionary<string, List<Condition>> Filters, List<string> LockedStates, bool Attachments,
    Reversal? Reversal, Dictionary<string, string> Sources, bool Rules, Screen Screen, List<Total> Totals, List<Child> Children, Flow? Workflow, List<Booking>? Bookings = null,
    Dictionary<string, List<string>>? Limits = null, NumberBy? NumberBy = null, Dictionary<string, StepOptions>? Steps = null, List<Check>? Checks = null, List<Move>? Moves = null,
    List<string>? OwnChanges = null, Dictionary<string, List<Condition>>? Creates = null, List<string>? TitleAr = null, List<string>? AttachmentRoles = null,
    Copying? Copies = null, List<Fit>? Available = null, List<Hours>? Hours = null, Replacing? ReplacedIn = null, Dictionary<string, List<List<Way>>>? Reach = null, PersonDays? PersonDays = null);
/// <summary>A step from a record to another one: up over a reference, or down into lines, whose field <paramref name="Link"/> leads back.</summary>
public record Way(string Name, string Link);
/// <summary>What must be true of a resource, such as a driver, at the first and at the last minute of a period. Otherwise the message says why it is not available.</summary>
public record Fit(List<Condition> Where, string Message, string MessageAr);
public record Report(string Label, string LabelAr, string Entity, string GroupBy, string Measure, string Field, List<Condition> Where, List<string> Roles, string Chart, bool Dashboard,
    List<string>? Columns = null, string Sort = "", bool Descending = false, string? On = null, string? By = null, string? Period = null,
    List<Condition>? Every = null)
{
    /// <summary>Does the report look at what is true now? Then people can ask for another moment.</summary>
    public bool Momentary { get; } = Where.Any(Now);

    private static bool Now(Condition c) => c.Now is not null || c.All?.Any(Now) == true;
}
/// <summary>Somebody who gets a message besides the roles: the creator, or the user name in a field of the record or of its lines.</summary>
public record Who(bool Creator = false, string Field = "", string? Via = null);
public record Note(string Event, List<string> Roles, string Text, string TextAr, List<Who>? People = null);
/// <summary>Something that has not happened in time. It is open as long as its conditions hold.</summary>
public record Alert(string Key, string Label, string LabelAr, string Entity, List<Condition> Where, List<string> Roles, List<Who> People, string Text, string TextAr);
/// <summary>Roles that see, change and confirm settings besides the administrators.</summary>
public record SettingsAccess(List<string> Read, List<string> Change, List<string> Confirm);
/// <summary>One part of the manual: what somebody wants to do, and its steps in both languages.</summary>
public record Part(string Key, string Title, string TitleAr, List<string> Steps, List<string> StepsAr, List<string> Words, List<string> Roles);
/// <summary>Administrators change the rights of roles. Conflicts: rights that one role should not have together.</summary>
public record RightsPage(List<Conflict> Conflicts);
public record Conflict(List<string> Rights, string Message, string MessageAr);
/// <summary>Roles that see the errors of the application and that work on them, besides the administrators.</summary>
public record DefectAccess(List<string> See, List<string> Work);
/// <summary>A value that the assistant asks for. <see cref="After"/>: words before a name that belongs to it, such as from; <see cref="Words"/>: words beside its number;
/// <see cref="CountField"/>: the choices are also known by a number, such as 40 seats; <see cref="Offer"/>: the assistant suggests the first choice that is possible.</summary>
public record Asking(string Field, List<string> After, List<string> Words, string CountField, List<string> CountWords, bool Offer, bool Optional, Dictionary<string, AskedChoice>? Choices = null);
/// <summary>Other words for a value of a list, and the hour of the start from which it is meant when nothing was said: night from 18.</summary>
public record AskedChoice(List<string>? Words = null, int? FromHour = null);
/// <summary>A line below the record that the assistant prepares, such as a stop with its time or a driver.</summary>
public record AskingLine(string Entity, string Field, List<string> Words, string From, string To, string Number, string Place, bool Offer, Dictionary<string, JsonElement> Set);
public record Preparing(string Entity, List<Asking> Fields, List<AskingLine> Lines, string Ready, MadeAs? As = null);
/// <summary>The values are asked for with the fields of one table, and make a record of another one with its legs: a request becomes a trip. <paramref name="Values"/>: field of the record, field of the request.</summary>
public record MadeAs(string Entity, Dictionary<string, string> Values, AskedLegs Legs, List<string> Back, List<string> Onward, string Step);
public record AskedLegs(string Entity, string Link, string From, string To, string Start, string End, string Origin, string Destination);
/// <summary>Who uses the assistant, who sees what it did, what it can prepare, and other words for tables and states.</summary>
public record Assisting(List<string> Roles, List<string> See, Preparing Prepare, Dictionary<string, List<string>> Words, List<Example> Examples, string Name = "", string NameAr = "", string Avatar = "star", bool Voice = false);
public record Example(string Text, string TextAr);
/// <summary><see cref="About"/>: the page is about one record of this table, such as one driver.</summary>
public record Dashboard(string Key, string Label, string LabelAr, List<string> Roles, string? About = null, List<string>? Facts = null, List<DeskLines>? Show = null);
/// <summary>One page on which a record is written together with its lines and their lines, such as a trip with its legs and stops.</summary>
public record Composing(string Title, string TitleAr, string Step, List<ComposePart> Parts);
/// <summary>A part of that page: fields of the record, or lines. <see cref="Facts"/>: what is shown about a chosen record, for example the seats of the vehicle.</summary>
public record ComposePart(string Key, string Title, string TitleAr, string Note, string NoteAr, List<string>? Fields = null, ComposeLines? Lines = null, Dictionary<string, List<string>>? Facts = null);
/// <summary>Lines in their order. <see cref="Follow"/>: a field of a line that begins with the value of a field of the line before.</summary>
public record ComposeLines(string Entity, string Link, string Order, int Minimum, Dictionary<string, string> Follow, List<string> Fields, List<ComposeLines> Lines, Dictionary<string, List<string>>? Facts = null, ComposeEach? Each = null);
/// <summary>A new record begins with one line for each line of the chosen record, such as each leg of the trip.</summary>
public record ComposeEach(string Of, string Entity, string Link, Dictionary<string, string> Values);
/// <summary>A page for one kind of work, such as the departures of a station: the records that wait, what to know about them, and what to do.</summary>
public record Desk(string Key, string Label, string LabelAr, string Icon, string Note, string NoteAr, List<string> Roles, string Entity, List<Condition> Where, List<string> Columns, List<string> Actions, List<string> Facts,
    List<DeskLines> Show, DeskRecord? Record, bool Compare, bool Map, string Group, string GroupAr, Dictionary<string, List<string>>? Above = null);
public record DeskLines(string Entity, string Link, List<string> Columns, string Of = "");
/// <summary>A record that is written on this page about the chosen one, such as a departure of a leg.</summary>
public record DeskRecord(string Entity, string Link, string Label, string LabelAr);
/// <summary>Where the stations, legs and stops for the map are.</summary>
public record Mapping(string Entity, List<string> Active, string Station, string Latitude, string Longitude, MapLegs Legs, MapStops? Stops, List<string> Roles, string Label, string LabelAr);
public record MapLegs(string Entity, string Link, string From, string To, string Order, string Departed, string Arrived, string Planned, string Distance = "");
public record MapStops(string Entity, string Link, string Station, string Order, string Kind);
/// <summary>Planned, station and recorded values of the same thing beside each other. Each column names a field of the lines.</summary>
public record Comparing(string Entity, string Lines, string Link, string Order, List<string> Title, List<Compared> Columns, int Late);
public record Compared(string Key, string Label, string LabelAr, string From, string To);

/// <summary>The definition of this application, made from its approved blueprint (definition.json).</summary>
public record Definition(string Name, string NameAr, string Blueprint, List<string> Languages, string Currency, string Timezone, Dictionary<string, Role> Roles,
    Dictionary<string, Entity> Entities, List<Module> Modules, Dictionary<string, Report> Reports, List<Note> Notifications, List<DataLimit>? DataLimits = null,
    bool? Codes = null, List<string>? Exports = null, Dictionary<string, Setting>? Settings = null, List<Alert>? Alerts = null, List<Dashboard>? Dashboards = null,
    List<string>? ReportFilters = null, SettingsAccess? SettingsAccess = null, DefectAccess? Defects = null, Assisting? Assistant = null, RightsPage? Rights = null, List<Part>? Manual = null,
    Dictionary<string, Composing>? Compose = null, List<Desk>? Desks = null, Mapping? Map = null, List<Comparing>? Compare = null, bool? Library = null)
{
    public static readonly JsonSerializerOptions Json = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
        Converters = { new JsonStringEnumConverter() },
    };

    /// <summary>The definition with the rights that count now.</summary>
    public static Definition All => _all;

    private static volatile Definition _all = Read();

    /// <summary>Grows with every change of the rights, so an open page knows that its menu is old.</summary>
    public static int Changes { get; private set; }

    /// <summary>The definition as the blueprint gave it.</summary>
    public static Definition Read() => JsonSerializer.Deserialize<Definition>(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "definition.json")), Json)
        ?? throw new InvalidOperationException("definition.json is empty.");

    public static void Replace(Definition d)
    {
        var same = JsonSerializer.Serialize(d, Json) == JsonSerializer.Serialize(_all, Json);
        _all = d;
        if (!same) Changes++;
    }

    private const string Seconds = "yyyy-MM-dd'T'HH:mm:ss";

    public static Entity Of(string name) => All.Entities.GetValueOrDefault(name) ?? throw ApiError.NotFound();

    /// <summary>Steps that only a change of another record makes; nobody can choose them.</summary>
    public static bool Automatic(string entity, string action) =>
        All.Entities.Values.Any(e => e.Moves?.Any(m => m.Action != "" && m.Action == action && e.Fields[m.Link].To == entity) == true)
        || All.Entities.Values.Any(e => e.Steps?.Values.Any(s => s.Below?.GetValueOrDefault(entity) == action) == true);

    /// <summary>The time in UTC, without a zone.</summary>
    public static string Now(long later = 0) => DateTime.UtcNow.AddSeconds(later).ToString(Seconds, CultureInfo.InvariantCulture);

    /// <summary>A time as the database keeps it.</summary>
    public static string? Stored(string? moment) => moment?.Replace('T', ' ');

    public static string? Iso(object? v) => v?.ToString()?.Replace(' ', 'T');

    /// <summary>A stored time on the clock of the people who use the application, for a message.</summary>
    /// <summary>The day of a stored time where the application is used.</summary>
    public static string Day(object stored) => TimeZoneInfo.ConvertTimeFromUtc(Moment(stored), TimeZoneInfo.FindSystemTimeZoneById(All.Timezone)).ToString("yyyy-MM-dd", CultureInfo.InvariantCulture);

    public static string Clock(object? stored) => TimeZoneInfo.ConvertTimeFromUtc(Moment(stored), TimeZoneInfo.FindSystemTimeZoneById(All.Timezone)).ToString("yyyy-MM-dd HH:mm", CultureInfo.InvariantCulture);

    /// <summary>The stored time for a time on that clock, or null when the text is no time.</summary>
    public static string? FromClock(string text) => DateTime.TryParseExact(text, ["yyyy-MM-dd'T'HH:mm", "yyyy-MM-dd HH:mm", Seconds], CultureInfo.InvariantCulture, DateTimeStyles.None, out var t)
        ? Stored(TimeZoneInfo.ConvertTimeToUtc(t, TimeZoneInfo.FindSystemTimeZoneById(All.Timezone)).ToString(Seconds, CultureInfo.InvariantCulture)) : null;

    /// <summary>How many minutes the clock of the people who use the application is ahead of UTC now.</summary>
    public static int Ahead() => (int)TimeZoneInfo.FindSystemTimeZoneById(All.Timezone).GetUtcOffset(DateTime.UtcNow).TotalMinutes;

    /// <summary>A stored time, moved by some minutes.</summary>
    public static string Moved(object? stored, int minutes) => Stored(Moment(stored).AddMinutes(minutes).ToString(Seconds, CultureInfo.InvariantCulture))!;

    public static DateTime Moment(object? stored) => DateTime.ParseExact(Iso(stored)![..19], Seconds, CultureInfo.InvariantCulture);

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
