package application.core;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import tools.jackson.databind.DeserializationFeature;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.json.JsonMapper;
import java.io.IOException;
import java.io.InputStream;
import java.io.UncheckedIOException;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.time.format.DateTimeFormatter;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** The definition of this application, made from its approved blueprint (definition.json). */
@JsonIgnoreProperties(ignoreUnknown = true)
public record Definition(String name, @JsonProperty("name_ar") String nameAr, String blueprint, List<String> languages, String currency, String timezone,
                         LinkedHashMap<String, Role> roles, LinkedHashMap<String, Entity> entities, List<Module> modules,
                         LinkedHashMap<String, Report> reports, List<Note> notifications) {
    public record Role(String label, @JsonProperty("label_ar") String labelAr, List<String> includes) { }

    public record Module(String key, String label, @JsonProperty("label_ar") String labelAr, List<String> entities) { }

    public record Value(Object value, String label, @JsonProperty("label_ar") String labelAr) { }

    public record Compute(String op, List<String> fields) { }

    public record Rollup(String entity, String link, String field, String fn) { }

    public record Condition(String field, String op, Object value, String user) { }

    public record Field(String type, String label, @JsonProperty("label_ar") String labelAr, String help, @JsonProperty("help_ar") String helpAr,
                        boolean required, int length, Object min, Object max, int precision, int scale, List<Value> values,
                        @JsonProperty("default") Object initial, boolean unique, String to, boolean cascade,
                        @JsonProperty("read_roles") List<String> readRoles, @JsonProperty("write_roles") List<String> writeRoles,
                        @JsonProperty("filter_by") LinkedHashMap<String, String> filterBy, List<Condition> choices, String sort, boolean descending,
                        Compute compute, Rollup rollup, String format, boolean given) { }

    public record Section(String title, @JsonProperty("title_ar") String titleAr, int columns, List<String> fields) { }

    public record Screen(List<String> columns, List<Section> sections, String sort, boolean descending, boolean hidden) { }

    public record State(String label, @JsonProperty("label_ar") String labelAr, @JsonProperty("final") boolean last, int hours) { }

    public record Step(String label, @JsonProperty("label_ar") String labelAr, List<String> from, String to, List<String> roles, boolean comment, boolean approvals) { }

    public record Flow(String key, LinkedHashMap<String, State> states, LinkedHashMap<String, Step> transitions) { }

    public record Reversal(List<String> states, List<String> roles, List<String> negate) { }

    public record Total(String entity, String field, String link) { }

    public record Child(String entity, String field) { }

    public record Entity(String label, @JsonProperty("label_ar") String labelAr, String plural, @JsonProperty("plural_ar") String pluralAr, List<String> title,
                         String number, LinkedHashMap<String, Field> fields, List<List<String>> unique, Map<String, List<String>> access, Map<String, String> scopes,
                         Map<String, List<Condition>> filters, @JsonProperty("locked_states") List<String> lockedStates, boolean attachments, Reversal reversal,
                         LinkedHashMap<String, String> sources, boolean rules, Screen screen, List<Total> totals, List<Child> children, Flow workflow) { }

    public record Report(String label, @JsonProperty("label_ar") String labelAr, String entity, @JsonProperty("group_by") String groupBy, String measure, String field,
                         List<Condition> where, List<String> roles, String chart, boolean dashboard) { }

    public record Note(String event, List<String> roles, String text, @JsonProperty("text_ar") String textAr) { }

    public static final ObjectMapper JSON = JsonMapper.builder().enable(DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS).build();
    public static final DateTimeFormatter SECONDS = DateTimeFormatter.ofPattern("uuuu-MM-dd'T'HH:mm:ss");
    private static final Definition ALL = read();

    private static Definition read() {
        try (InputStream in = Definition.class.getResourceAsStream("/definition.json")) {
            return JSON.readValue(in, Definition.class);
        } catch (IOException e) {
            throw new UncheckedIOException(e);
        }
    }

    public static Definition all() {
        return ALL;
    }

    public static Entity entity(String name) {
        Entity e = ALL.entities().get(name);
        if (e == null) throw ApiError.notFound();
        return e;
    }

    /** The time in the database: UTC, without a zone. */
    public static String now() {
        return db(moment(LocalDateTime.now(ZoneOffset.UTC)));
    }

    public static String later(long seconds) {
        return db(moment(LocalDateTime.now(ZoneOffset.UTC).plusSeconds(seconds)));
    }

    private static String moment(LocalDateTime t) {
        return t.format(SECONDS);
    }

    static String db(String moment) {
        return moment.replace('T', ' ');
    }

    /** A time from the database as the application writes it. */
    public static String iso(Object v) {
        if (v == null) return null;
        if (v instanceof java.sql.Timestamp t) return t.toLocalDateTime().format(SECONDS);
        return v.toString().replace(' ', 'T');
    }

    /** The day of the people who use the application. */
    static String today() {
        return LocalDate.now(ZoneId.of(ALL.timezone())).toString();
    }
}
