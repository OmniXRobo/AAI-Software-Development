package application.core;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** A request that cannot be done. The code is for the program, the message for the person. */
public final class ApiError extends RuntimeException {
    public final int status;
    public final String code;
    public final Map<String, String> fields;
    public final List<String> reasons;

    public ApiError(int status, String code, String message, Map<String, String> fields, List<String> reasons) {
        super(message);
        this.status = status;
        this.code = code;
        this.fields = fields;
        this.reasons = reasons;
    }

    public ApiError(int status, String code, String message) {
        this(status, code, message, Map.of(), List.of());
    }

    public static ApiError invalid(Map<String, String> fields) {
        return new ApiError(422, "validation", "Some values are not valid.", fields, List.of());
    }

    public static ApiError notFound() {
        return new ApiError(404, "not_found", "This does not exist, or you may not see it.");
    }

    public static ApiError forbidden(String message) {
        return new ApiError(403, "forbidden", message);
    }

    public static ApiError forbidden() {
        return forbidden("Your role does not permit this.");
    }

    public Map<String, Object> body() {
        Map<String, Object> error = new LinkedHashMap<>();
        error.put("code", code);
        error.put("message", getMessage());
        error.put("fields", fields);
        error.put("reasons", reasons);
        return Map.of("error", error);
    }
}
