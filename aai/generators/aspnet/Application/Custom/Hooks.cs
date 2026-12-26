using Application.Core;

namespace Application.Custom;

/// <summary>Your own program parts. This file belongs to you: AAI creates it once and never overwrites it.</summary>
public static class Hooks
{
    /// <summary>Before the checks of a new or changed record. Return the values, changed or not; throw Application.Core.ApiError to refuse.</summary>
    public static Dictionary<string, object?> BeforeSave(string entity, Dictionary<string, object?> values, Person person) => values;

    /// <summary>After a change, inside its transaction. action: create, update, delete, total, reverse or a step of the workflow.</summary>
    public static void AfterSave(string entity, long id, string action, Person person)
    {
    }
}
