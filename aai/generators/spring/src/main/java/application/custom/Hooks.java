package application.custom;

import application.core.Person;
import java.util.Map;

/** Your own program parts. This file belongs to you: AAI creates it once and never overwrites it. */
public final class Hooks {
    private Hooks() { }

    /** Before the checks of a new or changed record. Return the values, changed or not; throw application.core.ApiError to refuse. */
    public static Map<String, Object> beforeSave(String entity, Map<String, Object> values, Person person) {
        return values;
    }

    /** After a change, inside its transaction. action: create, update, delete, total, reverse or a step of the workflow. */
    public static void afterSave(String entity, long id, String action, Person person) {
    }
}
