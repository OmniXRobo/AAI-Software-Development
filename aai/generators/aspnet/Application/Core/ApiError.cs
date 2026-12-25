namespace Application.Core;

/// <summary>A request that cannot be done. The code is for the program, the message for the person.</summary>
public sealed class ApiError(int status, string code, string message, Dictionary<string, string>? fields = null, IEnumerable<string>? reasons = null) : Exception(message)
{
    public int Status { get; } = status;
    public string Code { get; } = code;
    public Dictionary<string, string> Fields { get; } = fields ?? [];
    public List<string> Reasons { get; } = reasons?.ToList() ?? [];

    public object Body() => new { error = new { code = Code, message = Message, fields = Fields, reasons = Reasons } };

    public static ApiError Invalid(Dictionary<string, string> fields) => new(422, "validation", "Some values are not valid.", fields);

    public static ApiError NotFound() => new(404, "not_found", "This does not exist, or you may not see it.");

    public static ApiError Forbidden(string message = "Your role does not permit this.") => new(403, "forbidden", message);
}
