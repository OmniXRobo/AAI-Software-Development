namespace Application.Core;

/// <summary>A record to open: its table, its id and its title.</summary>
public sealed record Link(string Entity, long Id, string Title);

/// <summary>One thing that is wrong. <see cref="Place"/>: the line of a form with several tables, such as trip_leg.0. <see cref="Override"/>: the field in which an authorised person gives the reason to save anyway.</summary>
public sealed record Problem(string Code, string Message, string MessageAr, List<Link> Records, string Override = "", string Place = "", Dictionary<string, string>? Fields = null)
{
    [System.Text.Json.Serialization.JsonIgnore]
    public (string Entity, long Id) About { get; init; }
}

/// <summary>A request that cannot be done. The code is for the program, the message for the person.</summary>
public sealed class ApiError(int status, string code, string message, Dictionary<string, string>? fields = null, IEnumerable<string>? reasons = null) : Exception(message)
{
    public int Status { get; } = status;
    public string Code { get; } = code;
    public Dictionary<string, string> Fields { get; } = fields ?? [];
    public List<string> Reasons { get; } = reasons?.ToList() ?? [];
    /// <summary>The message in Arabic, when the blueprint gives one.</summary>
    public string Arabic { get; init; } = "";
    public int Number { get; init; }
    /// <summary>Each thing that is wrong, with the record it is about and the records it collides with.</summary>
    public List<Problem> Problems { get; init; } = [];

    public object Body() => new { error = new { code = Code, message = Message, message_ar = Arabic, number = Number, fields = Fields, reasons = Reasons,
        records = Problems.SelectMany(p => p.Records).Distinct().ToList(), problems = Problems } };

    public static ApiError Invalid(Dictionary<string, string> fields) => new(422, "validation", "Some values are not valid.", fields);

    public static ApiError NotFound() => new(404, "not_found", "This does not exist, or you may not see it.");

    public static ApiError ForPeople() => new(403, "assistant", "This decision needs a person.") { Arabic = "هذا القرار يتخذه شخص." };

    public static ApiError Forbidden(string message = "Your role does not permit this.") => new(403, "forbidden", message);
}
