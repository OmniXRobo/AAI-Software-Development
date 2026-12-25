package application.core;

import java.io.IOException;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.List;
import java.util.Locale;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

/** Content of attached files, outside the public addresses and named by its checksum. */
@Component
public class Files {
    private static final List<String> TYPES = List.of("pdf", "png", "jpg", "jpeg", "docx", "xlsx", "csv", "txt");
    private static final int LARGEST = 10 * 1024 * 1024;
    private final Path folder;

    Files(@Value("${app.storage}") String storage) {
        this.folder = Path.of(storage, "files");
    }

    static void check(String name, byte[] content) {
        String type = name.substring(name.lastIndexOf('.') + 1).toLowerCase(Locale.ROOT);
        if (!name.matches("[^\\x00-\\x1f/\\\\:*?\"<>|]{1,190}") || name.startsWith(".") || !TYPES.contains(type)) {
            throw new ApiError(422, "file", "Permitted are files of the types " + String.join(", ", TYPES) + ".");
        }
        if (content.length == 0 || content.length > LARGEST) throw new ApiError(422, "file", "A file has at most 10 MB and is not empty.");
    }

    static String sha256(byte[] data) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(data));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    String keep(byte[] content) {
        String hash = sha256(content);
        try {
            java.nio.file.Files.createDirectories(folder);
            Path path = folder.resolve(hash);
            if (!java.nio.file.Files.exists(path)) {
                Path part = java.nio.file.Files.createTempFile(folder, "new", "");
                java.nio.file.Files.write(part, content);
                java.nio.file.Files.move(part, path, StandardCopyOption.REPLACE_EXISTING);
            }
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
        return hash;
    }

    byte[] read(String hash) {
        try {
            byte[] content = java.nio.file.Files.readAllBytes(folder.resolve(hash));
            if (sha256(content).equals(hash)) return content;
        } catch (IOException e) {
            // the same answer as for a damaged file
        }
        throw new ApiError(500, "file", "The stored file is missing or damaged.");
    }
}
