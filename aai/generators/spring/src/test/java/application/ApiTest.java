package application;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;

import application.core.Auth;
import application.core.Definition;
import application.core.Records;
import java.io.IOException;
import java.nio.file.Files;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.resttestclient.TestRestTemplate;
import org.springframework.boot.resttestclient.autoconfigure.AutoConfigureTestRestTemplate;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

/** What must hold for every entity, whatever the blueprint says. */
@AutoConfigureTestRestTemplate
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class ApiTest {
    private static final String PASSWORD = "Only-for-tests-42";

    @Autowired TestRestTemplate http;
    @Autowired Auth auth;
    @Autowired Records.Jobs jobs;

    @DynamicPropertySource
    static void settings(DynamicPropertyRegistry r) throws IOException {
        String folder = Files.createTempDirectory("application").toString();
        r.add("app.db.kind", () -> "sqlite");
        r.add("app.db.name", () -> folder + "/test.sqlite");
        r.add("app.storage", () -> folder);
        r.add("app.admin-password", () -> PASSWORD);
    }

    private int ask(HttpMethod method, String path, Object body, String token) {
        HttpHeaders headers = new HttpHeaders();
        if (token != null) headers.setBearerAuth(token);
        return http.exchange("/api/" + path, method, new HttpEntity<>(body, headers), String.class).getStatusCode().value();
    }

    private String signIn(String name) {
        return (String) http.postForObject("/api/login", Map.of("username", name, "password", PASSWORD), Map.class).get("token");
    }

    private void account(String name) {
        assertEquals(200, ask(HttpMethod.POST, "users", Map.of("username", name, "name", name, "password", PASSWORD, "must_change", false, "roles", List.of()), signIn("admin")));
    }

    @Test
    void nothingWithoutSignIn() {
        for (String name : Definition.all().entities().keySet()) {
            assertEquals(401, ask(HttpMethod.GET, "records/" + name, null, null));
            assertEquals(401, ask(HttpMethod.GET, "records/" + name, null, "wrong"));
        }
        assertEquals(401, ask(HttpMethod.GET, "meta", null, null));
        assertEquals(401, ask(HttpMethod.GET, "users", null, null));
    }

    @Test
    void anAccountWithoutARoleChangesNothing() {
        account("nobody");
        String token = signIn("nobody");
        Definition.all().entities().forEach((name, e) -> {
            assertEquals(403, ask(HttpMethod.POST, "records/" + name, Map.of("values", Map.of()), token));
            assertEquals(e.access().get("read").contains("*") ? 200 : 403, ask(HttpMethod.GET, "records/" + name, null, token));
        });
        assertEquals(403, ask(HttpMethod.GET, "users", null, token));
        assertEquals(403, ask(HttpMethod.GET, "audit", null, token));
    }

    @Test
    void theAccountIsLockedAfterFiveWrongPasswords() {
        account("locked");
        for (int i = 0; i < 5; i++) assertEquals(true, null == http.postForObject("/api/login", Map.of("username", "locked", "password", "wrong-" + i), Map.class).get("token"));
        assertNull(signIn("locked"));
    }

    @Test
    void aCookieAloneChangesNothing() {
        HttpHeaders headers = new HttpHeaders();
        headers.add("Cookie", "app_session=" + signIn("admin"));
        assertEquals(403, http.exchange("/api/units", HttpMethod.POST, new HttpEntity<>(Map.of("kind", "company", "code", "A", "name", "A"), headers), String.class).getStatusCode().value());
    }

    @Test
    void theFirstAccountIsMadeOnce() {
        assertNull(auth.first());
        assertEquals(0, jobs.tick());
    }
}
