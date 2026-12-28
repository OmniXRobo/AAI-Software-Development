package application.core;

import com.zaxxer.hikari.HikariDataSource;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.function.Supplier;
import java.util.regex.Pattern;
import javax.sql.DataSource;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.dao.DataAccessException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.support.JdbcTransactionManager;
import org.springframework.stereotype.Component;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionTemplate;

/** The connection to the database, and the few things in which PostgreSQL and SQLite differ. */
@Component
public class Database {
    /** A part of a query with its values. Values are always bound, never written into the text. */
    public static final class Sql {
        private static final Pattern NAME = Pattern.compile("[A-Za-z_][A-Za-z0-9_]{0,62}");
        final StringBuilder text = new StringBuilder();
        final List<Object> values = new ArrayList<>();

        public Sql(String text, Object... values) {
            add(text, values);
        }

        public Sql add(String more, Object... with) {
            text.append(more);
            Collections.addAll(values, with);
            return this;
        }

        /** A table or column. Names cannot be bound as values, so only a plain name gets into the text. */
        public Sql name(String name) {
            if (!NAME.matcher(name).matches()) throw new IllegalArgumentException("Not a name of a table or column: " + name);
            text.append(name);
            return this;
        }

        /** Several columns, each with the same text behind it. */
        public Sql names(Collection<String> names, String each) {
            String between = "";
            for (String n : names) {
                add(between).name(n).add(each);
                between = ", ";
            }
            return this;
        }

        public Sql add(Sql other) {
            text.append(other.text);
            values.addAll(other.values);
            return this;
        }
    }

    @Configuration
    static class Source {
        @Bean
        DataSource dataSource(@Value("${app.db.kind}") String kind, @Value("${app.db.host}") String host, @Value("${app.db.port}") String port,
                              @Value("${app.db.name}") String name, @Value("${app.db.user}") String user, @Value("${app.db.password}") String password,
                              @Value("${app.db.sslmode}") String sslmode) {
            HikariDataSource source = new HikariDataSource();
            if (kind.equals("sqlite")) {
                source.setJdbcUrl("jdbc:sqlite:" + name + "?foreign_keys=true&busy_timeout=10000&journal_mode=WAL&transaction_mode=IMMEDIATE");
            } else if (kind.equals("pgsql")) {
                source.setJdbcUrl("jdbc:postgresql://" + host + ":" + port + "/" + name + "?stringtype=unspecified&sslmode=" + sslmode);
                source.setUsername(user);
                source.setPassword(password);
            } else {
                throw new IllegalArgumentException("DB_CONNECTION must be pgsql or sqlite.");
            }
            return source;
        }
    }

    private final JdbcTemplate jdbc;
    private final TransactionTemplate work;
    private final TransactionTemplate part;
    private final boolean postgres;

    Database(JdbcTemplate jdbc, DataSource source, @Value("${app.db.kind}") String kind) {
        this.jdbc = jdbc;
        this.postgres = kind.equals("pgsql");
        this.work = new TransactionTemplate(new JdbcTransactionManager(source));
        this.part = new TransactionTemplate(work.getTransactionManager());
        this.part.setPropagationBehavior(TransactionDefinition.PROPAGATION_NESTED);
    }

    public List<Map<String, Object>> rows(Sql q) {
        return jdbc.queryForList(q.text.toString(), q.values.toArray());
    }

    public List<Map<String, Object>> rows(String text, Object... values) {
        return rows(new Sql(text, values));
    }

    public Map<String, Object> row(String text, Object... values) {
        List<Map<String, Object>> found = rows(text, values);
        return found.isEmpty() ? null : found.get(0);
    }

    public Map<String, Object> row(Sql q) {
        List<Map<String, Object>> found = rows(q);
        return found.isEmpty() ? null : found.get(0);
    }

    public long count(Sql from) {
        return ((Number) rows(new Sql("SELECT count(*) AS n ").add(from)).get(0).get("n")).longValue();
    }

    public int run(String text, Object... values) {
        return jdbc.update(text, values);
    }

    public int run(Sql q) {
        return jdbc.update(q.text.toString(), q.values.toArray());
    }

    /** Insert and give the new id. */
    public long insert(String table, Map<String, Object> row) {
        Sql q = new Sql("INSERT INTO ").name(table).add(" (").names(row.keySet(), "").add(") VALUES (")
                .add(String.join(", ", Collections.nCopies(row.size(), "?")), row.values().toArray()).add(") RETURNING id");
        return ((Number) rows(q).get(0).get("id")).longValue();
    }

    /** Whoever changes a record waits for the one before. SQLite has one writer at a time anyway. */
    String lock() {
        return postgres ? " FOR UPDATE" : "";
    }

    /** All or nothing. */
    public <T> T transaction(Supplier<T> job) {
        return work.execute(s -> job.get());
    }

    /** A part of a transaction that can fail alone. */
    <T> T part(Supplier<T> job) {
        return part.execute(s -> job.get());
    }

    /** unique, reference or "" */
    static String broken(DataAccessException e) {
        Throwable t = e;
        while (t.getCause() != null) t = t.getCause();
        String state = t instanceof java.sql.SQLException s && s.getSQLState() != null ? s.getSQLState() : "";
        String said = String.valueOf(t.getMessage());
        if (state.equals("23505") || said.contains("CONSTRAINT_UNIQUE")) return "unique";
        return state.equals("23503") || said.contains("CONSTRAINT_FOREIGNKEY") ? "reference" : "";
    }

    /** Runs the steps of the database that have not run yet, each in a transaction of its own. */
    public void migrate() {
        run("CREATE TABLE IF NOT EXISTS sys_migrations (step INTEGER PRIMARY KEY, done_at VARCHAR(30) NOT NULL)");
        for (int i = 1; ; i++) {
            String name = String.format("/database/%04d.%s.sql", i, postgres ? "pgsql" : "sqlite");
            String text;
            try (var in = Database.class.getResourceAsStream(name)) {
                if (in == null) return;
                text = new String(in.readAllBytes(), StandardCharsets.UTF_8).replace("\r\n", "\n");
            } catch (IOException e) {
                throw new IllegalStateException(e);
            }
            int step = i;
            if (!postgres && text.startsWith("PRAGMA foreign_keys=OFF")) {
                remake(step, text.split(";\n\n"));
                continue;
            }
            transaction(() -> {
                if (run("INSERT INTO sys_migrations (step, done_at) VALUES (?, ?) ON CONFLICT DO NOTHING", step, Definition.now()) == 1) {
                    for (String statement : text.split(";\n\n")) if (!statement.isBlank()) jdbc.execute(statement);
                }
                return null;
            });
        }
    }

    /** SQLite makes a changed table again. The links between the tables rest meanwhile, which is only possible outside of a transaction,
     * so such a step has a transaction of its own. */
    private void remake(int step, String[] statements) {
        if (row("SELECT step FROM sys_migrations WHERE step = ?", step) != null) return;
        jdbc.execute((java.sql.Connection connection) -> {
            boolean begun = false;
            try (var command = connection.createStatement(); var done = connection.prepareStatement("INSERT INTO sys_migrations (step, done_at) VALUES (?, ?)")) {
                done.setInt(1, step);
                done.setString(2, Definition.now());
                try {
                    for (String each : statements) {
                        String text = each.trim();
                        if (text.isEmpty()) continue;
                        if (text.equals("COMMIT")) done.executeUpdate();
                        command.execute(text);
                        begun = text.equals("BEGIN IMMEDIATE") || begun && !text.equals("COMMIT");
                    }
                } catch (java.sql.SQLException e) {
                    if (begun) command.execute("ROLLBACK");
                    throw e;
                } finally {
                    command.execute("PRAGMA foreign_keys=ON");
                }
            }
            return null;
        });
    }
}
