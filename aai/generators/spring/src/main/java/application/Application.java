package application;

import application.core.Auth;
import application.core.Database;
import application.core.Records;
import java.util.List;
import org.springframework.beans.factory.SmartInitializingSingleton;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.WebApplicationType;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Profile;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/** Starts the application. With the word "tick" it only runs the regular job once and ends. */
@SpringBootApplication
public class Application {
    public static void main(String[] args) {
        SpringApplication app = new SpringApplication(Application.class);
        if (List.of(args).contains("tick")) {
            app.setWebApplicationType(WebApplicationType.NONE);
            app.setAdditionalProfiles("once");
            try (var context = app.run(args)) {
                System.out.println(context.getBean(Records.Jobs.class).tick() + " records moved.");
            }
            return;
        }
        app.setAdditionalProfiles("server");
        app.run(args);
    }

    /** Before the first request can arrive. */
    @Bean
    SmartInitializingSingleton prepare(Database database, Auth auth) {
        return () -> {
            database.migrate();
            String said = auth.first();
            if (said != null) System.out.println(said);
        };
    }

    @Component
    @EnableScheduling
    @Profile("server")
    static class Regular {
        private final Records.Jobs jobs;

        Regular(Records.Jobs jobs) {
            this.jobs = jobs;
        }

        @Scheduled(fixedDelay = 900_000, initialDelay = 60_000)
        void run() {
            jobs.tick();
        }
    }
}
