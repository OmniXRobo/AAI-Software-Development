package application.core;

import java.util.ArrayList;
import java.util.List;

/** Tables as CSV files (RFC 4180, UTF-8). */
final class Csv {
    private Csv() { }

    /** A text that a spreadsheet would read as a formula gets a sign in front. */
    static String line(List<Object> cells) {
        List<String> out = new ArrayList<>();
        for (Object v : cells) {
            String text = v == null ? "" : v.toString();
            if (!text.isEmpty() && "=+-@\t\r".indexOf(text.charAt(0)) >= 0 && !text.matches("-?[0-9]+(\\.[0-9]+)?")) text = "'" + text;
            out.add(text.matches("(?s).*[\",\r\n].*") ? '"' + text.replace("\"", "\"\"") + '"' : text);
        }
        return String.join(",", out) + "\r\n";
    }

    static List<List<String>> read(String given) {
        String text = given.replace("\r\n", "\n") + "\n";
        List<List<String>> rows = new ArrayList<>();
        List<String> row = new ArrayList<>();
        StringBuilder cell = new StringBuilder();
        boolean quoted = false;
        for (int i = text.startsWith("\uFEFF") ? 1 : 0; i < text.length(); i++) {
            char c = text.charAt(i);
            if (quoted) {
                if (c != '"') {
                    cell.append(c);
                } else if (i + 1 < text.length() && text.charAt(i + 1) == '"') {
                    cell.append('"');
                    i++;
                } else {
                    quoted = false;
                }
            } else if (c == '"' && cell.isEmpty()) {
                quoted = true;
            } else if (c == ',' || c == '\n') {
                row.add(cell.toString());
                cell.setLength(0);
                if (c == '\n') {
                    if (!row.equals(List.of(""))) rows.add(row);
                    row = new ArrayList<>();
                }
            } else {
                cell.append(c);
            }
        }
        return rows;
    }
}
